//! STL reading, vertex welding and planar face grouping (counterpart of importers.group_planar_facets).
use std::collections::HashMap;
use std::hash::{BuildHasherDefault, Hasher};

use numpy::{IntoPyArray, PyArray1, PyArray2, PyReadonlyArray2, PyArrayMethods};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use rayon::prelude::*;

/// Keys are already well mixed integers, so a multiply is enough of a hash.
#[derive(Default)]
struct Mix(u64);
impl Hasher for Mix {
    fn finish(&self) -> u64 {
        self.0 ^ (self.0 >> 32)
    }
    fn write(&mut self, bytes: &[u8]) {
        for b in bytes {
            self.write_u64(*b as u64);
        }
    }
    fn write_u32(&mut self, v: u32) {
        self.write_u64(v as u64);
    }
    fn write_u64(&mut self, v: u64) {
        self.0 = (self.0.rotate_left(23) ^ v).wrapping_mul(0x9E37_79B9_7F4A_7C15);
    }
}
type Map<K, V> = HashMap<K, V, BuildHasherDefault<Mix>>;

fn binary_triangles(data: &[u8]) -> Option<Vec<[[f32; 3]; 3]>> {
    if data.len() < 84 {
        return None;
    }
    let count = u32::from_le_bytes(data[80..84].try_into().ok()?) as usize;
    if data.len() < 84 + count.checked_mul(50)? || count == 0 {
        return None;
    }
    // an ASCII file can be long enough by accident: the declared size has to fit, not only be smaller
    if data.starts_with(b"solid") && data.len() != 84 + count * 50 {
        return None;
    }
    Some(
        data[84..84 + count * 50]
            .par_chunks_exact(50)
            .map(|record| {
                let mut t = [[0f32; 3]; 3];
                for (v, vertex) in t.iter_mut().enumerate() {
                    for (a, value) in vertex.iter_mut().enumerate() {
                        let at = 12 + v * 12 + a * 4;
                        *value = f32::from_le_bytes(record[at..at + 4].try_into().unwrap());
                    }
                }
                t
            })
            .collect(),
    )
}

fn ascii_triangles(data: &[u8]) -> Result<Vec<[[f32; 3]; 3]>, String> {
    let text = std::str::from_utf8(data).map_err(|_| "The STL file is neither binary nor text.".to_string())?;
    let mut out = Vec::new();
    let mut corner = 0;
    let mut t = [[0f32; 3]; 3];
    let mut words = text.split_ascii_whitespace();
    while let Some(word) = words.next() {
        if word.eq_ignore_ascii_case("vertex") {
            for value in t[corner].iter_mut() {
                *value = words.next().and_then(|w| w.parse().ok()).ok_or("The STL file has a broken vertex line.")?;
            }
            corner += 1;
            if corner == 3 {
                out.push(t);
                corner = 0;
            }
        }
    }
    Ok(out)
}

type Loaded<'py> = (Bound<'py, PyArray2<f64>>, Bound<'py, PyArray2<i64>>);

/// (vertices Nx3, faces Mx3): corners with identical coordinates share one vertex, in order of first use.
#[pyfunction]
pub fn load_stl<'py>(py: Python<'py>, path: &str) -> PyResult<Loaded<'py>> {
    let (points, faces) = py.detach(|| -> Result<(Vec<f64>, Vec<i64>), String> {
        let data = std::fs::read(path).map_err(|e| e.to_string())?;
        let triangles = match binary_triangles(&data) {
            Some(t) => t,
            None => ascii_triangles(&data)?,
        };
        if triangles.is_empty() {
            return Err("The STL file does not contain a triangle mesh.".into());
        }
        let mut seen: Map<[u32; 3], i64> = Map::default();
        seen.reserve(triangles.len());
        let mut points: Vec<f64> = Vec::with_capacity(triangles.len() * 2);
        let mut faces: Vec<i64> = Vec::with_capacity(triangles.len() * 3);
        for t in &triangles {
            for v in t {
                if !v.iter().all(|c| c.is_finite()) {
                    return Err("The STL file has a coordinate that is not a number.".into());
                }
                let key = v.map(|c| (c + 0.0).to_bits()); // -0.0 and 0.0 are one place
                let next = seen.len() as i64;
                let id = *seen.entry(key).or_insert_with(|| {
                    points.extend(v.iter().map(|c| (*c + 0.0) as f64));
                    next
                });
                faces.push(id);
            }
        }
        Ok((points, faces))
    })
    .map_err(PyValueError::new_err)?;
    let (n, m) = (points.len() / 3, faces.len() / 3);
    Ok((points.into_pyarray(py).reshape([n, 3])?, faces.into_pyarray(py).reshape([m, 3])?))
}

/// One face id per triangle; see importers.group_planar_facets for the rule.
#[pyfunction]
pub fn group_facets<'py>(
    py: Python<'py>, faces: PyReadonlyArray2<'py, i64>, normals: PyReadonlyArray2<'py, f64>, angle_deg: f64,
) -> PyResult<Bound<'py, PyArray1<i64>>> {
    let faces = faces.as_slice()?;
    let normals = normals.as_slice()?;
    let count = faces.len() / 3;
    if normals.len() != faces.len() {
        return Err(PyValueError::new_err("faces and normals differ in length"));
    }
    let labels = py.detach(|| {
        let limit = angle_deg.to_radians().cos();
        let dot = |a: usize, b: usize| -> f64 { (0..3).map(|k| normals[a * 3 + k] * normals[b * 3 + k]).sum() };
        // edges shared by exactly two triangles join them
        let mut edges: Vec<(i64, i64, u32)> = (0..count * 3)
            .into_par_iter()
            .map(|i| {
                let (f, c) = (i / 3, i % 3);
                let (a, b) = (faces[f * 3 + c], faces[f * 3 + (c + 1) % 3]);
                (a.min(b), a.max(b), f as u32)
            })
            .collect();
        edges.par_sort_unstable();
        let mut pairs: Vec<(u32, u32)> = Vec::with_capacity(count * 3 / 2);
        let mut i = 0;
        while i < edges.len() {
            let mut j = i + 1;
            while j < edges.len() && edges[j].0 == edges[i].0 && edges[j].1 == edges[i].1 {
                j += 1;
            }
            if j - i == 2 && edges[i].0 != edges[i].1 {
                let (a, b) = (edges[i].2, edges[i + 1].2);
                if a != b && dot(a as usize, b as usize) >= limit {
                    pairs.push((a, b));
                }
            }
            i = j;
        }
        let mut start = vec![0u32; count + 1];
        for (a, b) in &pairs {
            start[*a as usize + 1] += 1;
            start[*b as usize + 1] += 1;
        }
        for k in 0..count {
            start[k + 1] += start[k];
        }
        let mut fill = start.clone();
        let mut near = vec![0u32; pairs.len() * 2];
        for (a, b) in &pairs {
            near[fill[*a as usize] as usize] = *b;
            fill[*a as usize] += 1;
            near[fill[*b as usize] as usize] = *a;
            fill[*b as usize] += 1;
        }
        let mut labels = vec![-1i64; count];
        let mut next = 0;
        let mut stack: Vec<usize> = Vec::new();
        for seed in 0..count {
            if labels[seed] >= 0 {
                continue;
            }
            labels[seed] = next;
            stack.push(seed);
            while let Some(current) = stack.pop() {
                for &other in &near[start[current] as usize..start[current + 1] as usize] {
                    let other = other as usize;
                    if labels[other] < 0 && dot(other, seed) >= limit {
                        labels[other] = next;
                        stack.push(other);
                    }
                }
            }
            next += 1;
        }
        labels
    });
    Ok(labels.into_pyarray(py))
}
