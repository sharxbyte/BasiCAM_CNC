//! Nesting: the first free position for a part on a sheet (counterpart of nesting.py's try_sheet).
use pyo3::prelude::*;
use rayon::prelude::*;

type Point = (f64, f64);
type Rings = Vec<Vec<Point>>;

/// Overlaps shallower than this (mm) are touching, not overlapping.
const TOUCH: f64 = 1e-7;

struct Shape {
    edges: Vec<(Point, Point)>,
    bounds: (f64, f64, f64, f64),
}

impl Shape {
    fn new(rings: &Rings) -> Shape {
        let mut edges = Vec::new();
        let mut b = (f64::MAX, f64::MAX, f64::MIN, f64::MIN);
        for ring in rings {
            for k in 0..ring.len() {
                let (p, q) = (ring[k], ring[(k + 1) % ring.len()]);
                b = (b.0.min(p.0), b.1.min(p.1), b.2.max(p.0), b.3.max(p.1));
                if p != q {
                    edges.push((p, q));
                }
            }
        }
        Shape { edges, bounds: b }
    }

    fn moved(&self, x: f64, y: f64) -> Shape {
        let shift = |p: Point| (p.0 + x, p.1 + y);
        Shape {
            edges: self.edges.iter().map(|(a, b)| (shift(*a), shift(*b))).collect(),
            bounds: (self.bounds.0 + x, self.bounds.1 + y, self.bounds.2 + x, self.bounds.3 + y),
        }
    }

    /// Inside by more than TOUCH (holes count as outside).
    fn holds(&self, p: Point) -> bool {
        let b = self.bounds;
        if p.0 <= b.0 || p.0 >= b.2 || p.1 <= b.1 || p.1 >= b.3 {
            return false;
        }
        let mut inside = false;
        for (a, c) in &self.edges {
            if (a.1 > p.1) != (c.1 > p.1) && p.0 < (c.0 - a.0) * (p.1 - a.1) / (c.1 - a.1) + a.0 {
                inside = !inside;
            }
        }
        inside && self.edges.iter().all(|e| distance(p, e) > TOUCH)
    }
}

fn distance(p: Point, (a, b): &(Point, Point)) -> f64 {
    let (dx, dy) = (b.0 - a.0, b.1 - a.1);
    let t = (((p.0 - a.0) * dx + (p.1 - a.1) * dy) / (dx * dx + dy * dy)).clamp(0.0, 1.0);
    (p.0 - a.0 - t * dx).hypot(p.1 - a.1 - t * dy)
}

/// Signed distance of p from the line a-b.
fn side(a: Point, b: Point, p: Point) -> f64 {
    ((b.0 - a.0) * (p.1 - a.1) - (b.1 - a.1) * (p.0 - a.0)) / (b.0 - a.0).hypot(b.1 - a.1)
}

fn boundary_enters(a: &Shape, b: &Shape) -> bool {
    let bb = b.bounds;
    let mut cuts: Vec<f64> = Vec::new();
    for (p, q) in &a.edges {
        let (lo, hi) = ((p.0.min(q.0), p.1.min(q.1)), (p.0.max(q.0), p.1.max(q.1)));
        if hi.0 <= bb.0 + TOUCH || lo.0 >= bb.2 - TOUCH || hi.1 <= bb.1 + TOUCH || lo.1 >= bb.3 - TOUCH {
            continue;
        }
        cuts.clear();
        cuts.extend([0.0, 1.0]);
        let length = (q.0 - p.0).hypot(q.1 - p.1);
        for (c, d) in &b.edges {
            if c.0.max(d.0) < lo.0 - TOUCH || c.0.min(d.0) > hi.0 + TOUCH || c.1.max(d.1) < lo.1 - TOUCH
                || c.1.min(d.1) > hi.1 + TOUCH
            {
                continue;
            }
            let (d1, d2) = (side(*c, *d, *p), side(*c, *d, *q));
            let (d3, d4) = (side(*p, *q, *c), side(*p, *q, *d));
            if d1 * d2 < 0.0 && d3 * d4 < 0.0 && d1.abs().min(d2.abs()) > TOUCH && d3.abs().min(d4.abs()) > TOUCH {
                return true; // a real crossing
            }
            if d1 != d2 {
                let t = d1 / (d1 - d2);
                if t > 0.0 && t < 1.0 {
                    cuts.push(t);
                }
            }
            for e in [c, d] {
                let t = ((e.0 - p.0) * (q.0 - p.0) + (e.1 - p.1) * (q.1 - p.1)) / (length * length);
                if t > 0.0 && t < 1.0 {
                    cuts.push(t);
                }
            }
        }
        cuts.sort_by(f64::total_cmp);
        for w in cuts.windows(2) {
            let t = 0.5 * (w[0] + w[1]);
            if (w[1] - w[0]) * length > 2.0 * TOUCH && b.holds((p.0 + t * (q.0 - p.0), p.1 + t * (q.1 - p.1))) {
                return true;
            }
        }
    }
    false
}

/// The insides overlap; shared edges and corners do not count.
fn overlap(a: &Shape, b: &Shape) -> bool {
    let (p, q) = (a.bounds, b.bounds);
    if p.0 >= q.2 - TOUCH || q.0 >= p.2 - TOUCH || p.1 >= q.3 - TOUCH || q.1 >= p.3 - TOUCH {
        return false;
    }
    if boundary_enters(a, b) || boundary_enters(b, a) {
        return true;
    }
    // boundaries only touch: the same outline twice is the one overlap left
    a.edges.iter().any(|(p, q)| {
        let (dx, dy) = (q.0 - p.0, q.1 - p.1);
        let k = 1e-5 / dx.hypot(dy);
        let mid = ((p.0 + q.0) / 2.0, (p.1 + q.1) / 2.0);
        [(mid.0 - dy * k, mid.1 + dx * k), (mid.0 + dy * k, mid.1 - dx * k)].iter().any(|m| a.holds(*m) && b.holds(*m))
    })
}

/// (variant, x, y) of the lowest, then left-most free place. ``variants``: the grown outline per rotation with its
/// low corner at 0, 0 before growing; ``placed``: grown outlines on the sheet; ``room``: usable area of the grown outline.
#[pyfunction]
pub fn nest_position(
    py: Python<'_>, variants: Vec<Rings>, placed: Vec<Rings>, room: (f64, f64, f64, f64), xs: Vec<f64>, ys: Vec<f64>,
) -> Option<(usize, f64, f64)> {
    py.detach(|| {
        let placed: Vec<Shape> = placed.iter().map(Shape::new).collect();
        let mut best: Option<(usize, f64, f64)> = None;
        for (index, rings) in variants.iter().enumerate() {
            let shape = Shape::new(rings);
            let b = shape.bounds;
            let found = ys.par_iter().find_map_first(|&y| {
                if y + b.1 < room.1 || y + b.3 > room.3 || best.is_some_and(|k| y > k.2) {
                    return None;
                }
                xs.iter()
                    .filter(|&&x| x + b.0 >= room.0 && x + b.2 <= room.2)
                    .find(|&&x| {
                        let here = (b.0 + x, b.1 + y, b.2 + x, b.3 + y);
                        let mut moved: Option<Shape> = None;
                        !placed.iter().any(|p| {
                            let q = p.bounds;
                            if here.0 >= q.2 - TOUCH || q.0 >= here.2 - TOUCH || here.1 >= q.3 - TOUCH || q.1 >= here.3 - TOUCH {
                                return false;
                            }
                            overlap(moved.get_or_insert_with(|| shape.moved(x, y)), p)
                        })
                    })
                    .map(|&x| (x, y))
            });
            if let Some((x, y)) = found {
                if best.is_none_or(|k| (y, x) < (k.2, k.1)) {
                    best = Some((index, x, y));
                }
            }
        }
        best
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn square(x: f64, y: f64, s: f64) -> Vec<Point> {
        vec![(x, y), (x + s, y), (x + s, y + s), (x, y + s)]
    }

    #[test]
    fn touching_is_not_overlapping() {
        let a = Shape::new(&vec![square(0.0, 0.0, 10.0)]);
        assert!(!overlap(&a, &Shape::new(&vec![square(10.0, 0.0, 10.0)])));
        assert!(!overlap(&a, &Shape::new(&vec![square(10.0, 10.0, 3.0)])));
        assert!(overlap(&a, &Shape::new(&vec![square(9.999, 0.0, 10.0)])));
        assert!(overlap(&a, &Shape::new(&vec![square(2.0, 2.0, 3.0)]))); // inside
        assert!(overlap(&a, &Shape::new(&vec![square(0.0, 0.0, 10.0)]))); // the same
        assert!(overlap(&a, &Shape::new(&vec![vec![(0.0, 5.0), (5.0, 0.0), (10.0, 5.0), (5.0, 10.0)]]))); // corners on edges
    }

    #[test]
    fn a_part_fits_in_a_hole() {
        let frame = Shape::new(&vec![square(0.0, 0.0, 30.0), square(5.0, 5.0, 20.0)]);
        assert!(!overlap(&frame, &Shape::new(&vec![square(5.0, 5.0, 20.0)])));
        assert!(!overlap(&frame, &Shape::new(&vec![square(8.0, 8.0, 4.0)])));
        assert!(overlap(&frame, &Shape::new(&vec![square(4.0, 8.0, 4.0)])));
    }
}
