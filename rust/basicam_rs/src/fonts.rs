//! Installed fonts and their outlines. Files are memory mapped and read on all cores; text is shaped (kerning,
//! ligatures) like Qt does, and whatever needs right-to-left writing or a substitute font is left to Qt.
use std::path::{Path, PathBuf};

use numpy::{IntoPyArray, PyArray2, PyArrayMethods};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use rayon::prelude::*;
use rustybuzz::ttf_parser::{self, name_id, Face, GlyphId, OutlineBuilder, PlatformId, Tag};
use rustybuzz::UnicodeBuffer;

/// (family, style, path, face index, weight, italic, scripts, kind)
type Entry = (String, String, String, u32, u16, bool, Vec<&'static str>, &'static str);

/// A font covers a script when it has these letters.
const SCRIPTS: [(&str, &str); 7] = [
    ("Latin", "Aaz"),
    ("Cyrillic", "\u{416}\u{44f}"),
    ("Greek", "\u{3a9}\u{3b1}"),
    ("Arabic", "\u{639}\u{628}"),
    ("Hebrew", "\u{5d0}\u{5e9}"),
    ("CJK", "\u{4e2d}"),
    ("Indic", "\u{915}"),
];

fn font_dirs() -> Vec<PathBuf> {
    let var = |name: &str| std::env::var_os(name).map(PathBuf::from);
    let mut dirs = Vec::new();
    if cfg!(windows) {
        dirs.push(var("WINDIR").unwrap_or_else(|| "C:\\Windows".into()).join("Fonts"));
        dirs.extend(var("LOCALAPPDATA").map(|d| d.join("Microsoft\\Windows\\Fonts")));
    } else {
        dirs.extend(["/usr/share/fonts", "/usr/local/share/fonts"].map(PathBuf::from));
        dirs.extend(var("HOME").into_iter().flat_map(|h| [h.join(".fonts"), h.join(".local/share/fonts")]));
    }
    dirs
}

fn files(dir: &Path, depth: usize, out: &mut Vec<PathBuf>) {
    let Ok(entries) = std::fs::read_dir(dir) else { return };
    for entry in entries.flatten() {
        let path = entry.path();
        let Ok(kind) = entry.file_type() else { continue };
        if kind.is_dir() || (kind.is_symlink() && path.is_dir()) {
            if depth < 8 {
                files(&path, depth + 1, out);
            }
        } else if path
            .extension()
            .and_then(|e| e.to_str())
            .is_some_and(|e| ["ttf", "otf", "ttc", "otc"].iter().any(|k| e.eq_ignore_ascii_case(k)))
        {
            out.push(path);
        }
    }
}

fn map(path: &Path) -> Option<memmap2::Mmap> {
    let file = std::fs::File::open(path).ok()?;
    // SAFETY: installed fonts are not rewritten in place while they are read
    unsafe { memmap2::Mmap::map(&file).ok() }
}

fn name(face: &Face, ids: &[u16]) -> Option<String> {
    for id in ids {
        let mut first = None;
        for n in face.names() {
            if n.name_id != *id || !n.is_unicode() {
                continue;
            }
            let Some(text) = n.to_string() else { continue };
            if n.platform_id == PlatformId::Windows && n.language_id == 0x0409 {
                return Some(text);
            }
            first.get_or_insert(text);
        }
        if first.is_some() {
            return first;
        }
    }
    None
}

fn describe(path: &Path, data: &[u8], index: u32) -> Option<Entry> {
    let face = Face::parse(data, index).ok()?;
    let family = name(&face, &[name_id::TYPOGRAPHIC_FAMILY, name_id::FAMILY])?;
    let style = name(&face, &[name_id::TYPOGRAPHIC_SUBFAMILY, name_id::SUBFAMILY]).unwrap_or_else(|| "Regular".into());
    let has = |letters: &str| letters.chars().all(|c| face.glyph_index(c).is_some_and(|g| g.0 != 0));
    let scripts: Vec<&'static str> = SCRIPTS.iter().filter(|(_, letters)| has(letters)).map(|(s, _)| *s).collect();
    let os2 = face.raw_face().table(Tag::from_bytes(b"OS/2")).unwrap_or(&[]);
    let panose = |i: usize| os2.get(32 + i).copied().unwrap_or(0);
    let class = os2.get(30).copied().unwrap_or(0);
    let kind = if scripts.is_empty() || panose(0) == 5 || class == 12 {
        "Symbols"
    } else if face.is_monospaced() || (panose(0) == 2 && panose(3) == 9) {
        "Monospace"
    } else if panose(0) == 3 || class == 10 {
        "Script"
    } else if (panose(0) == 2 && (11..=15).contains(&panose(1))) || class == 8 {
        "Sans"
    } else if (panose(0) == 2 && (2..=10).contains(&panose(1))) || (1..=7).contains(&class) {
        "Serif"
    } else {
        ""
    };
    let italic = face.is_italic() || face.is_oblique();
    Some((family, style, path.to_string_lossy().into_owned(), index, face.weight().to_number(), italic, scripts, kind))
}

/// Every installed font face, sorted by family, weight and slant. ``dirs`` replaces the system's font folders.
#[pyfunction]
#[pyo3(signature = (dirs=None))]
pub fn scan_fonts(py: Python<'_>, dirs: Option<Vec<PathBuf>>) -> Vec<Entry> {
    py.detach(|| {
        let mut paths = Vec::new();
        for dir in dirs.unwrap_or_else(font_dirs) {
            files(&dir, 0, &mut paths);
        }
        let mut found: Vec<(String, Entry)> = paths
            .par_iter()
            .flat_map_iter(|path| {
                let Some(data) = map(path) else { return Vec::new() };
                let count = ttf_parser::fonts_in_collection(&data).unwrap_or(1);
                (0..count).filter_map(|i| describe(path, &data, i)).map(|e| (e.0.to_lowercase(), e)).collect()
            })
            .collect();
        found.par_sort_by(|(a, x), (b, y)| (a, x.4, x.5, &x.1, &x.2).cmp(&(b, y.4, y.5, &y.1, &y.2)));
        found.dedup_by(|(_, a), (_, b)| a.0 == b.0 && a.1 == b.1 && a.4 == b.4 && a.5 == b.5);
        found.into_iter().map(|(_, entry)| entry).collect()
    })
}

struct Pen {
    rings: Vec<Vec<[f64; 2]>>,
    ring: Vec<[f64; 2]>,
    origin: (f64, f64),
    tolerance: f64,
}

impl Pen {
    fn at(&self, x: f32, y: f32) -> [f64; 2] {
        [self.origin.0 + x as f64, self.origin.1 + y as f64]
    }
    fn last(&self) -> [f64; 2] {
        self.ring.last().copied().unwrap_or([self.origin.0, self.origin.1])
    }
    fn finish(&mut self) {
        let mut ring = std::mem::take(&mut self.ring);
        ring.dedup();
        while ring.len() > 1 && ring.first() == ring.last() {
            ring.pop();
        }
        if ring.len() > 2 {
            self.rings.push(ring);
        }
    }
}

/// Pieces that keep a curve whose second difference is ``bend`` within ``tolerance``.
fn pieces(bend: f64, factor: f64, tolerance: f64) -> usize {
    ((bend * factor / tolerance).sqrt().ceil() as usize).clamp(1, 256)
}

impl OutlineBuilder for Pen {
    fn move_to(&mut self, x: f32, y: f32) {
        self.finish();
        let p = self.at(x, y);
        self.ring.push(p);
    }
    fn line_to(&mut self, x: f32, y: f32) {
        let p = self.at(x, y);
        self.ring.push(p);
    }
    fn quad_to(&mut self, x1: f32, y1: f32, x: f32, y: f32) {
        let (a, b, c) = (self.last(), self.at(x1, y1), self.at(x, y));
        let bend = (a[0] - 2.0 * b[0] + c[0]).hypot(a[1] - 2.0 * b[1] + c[1]);
        let n = pieces(bend, 0.25, self.tolerance);
        for k in 1..=n {
            let t = k as f64 / n as f64;
            let u = 1.0 - t;
            self.ring.push([0, 1].map(|i| u * u * a[i] + 2.0 * u * t * b[i] + t * t * c[i]));
        }
    }
    fn curve_to(&mut self, x1: f32, y1: f32, x2: f32, y2: f32, x: f32, y: f32) {
        let (a, b, c, d) = (self.last(), self.at(x1, y1), self.at(x2, y2), self.at(x, y));
        let bend = |p: [f64; 2], q: [f64; 2], r: [f64; 2]| (p[0] - 2.0 * q[0] + r[0]).hypot(p[1] - 2.0 * q[1] + r[1]);
        let n = pieces(bend(a, b, c).max(bend(b, c, d)), 0.75, self.tolerance);
        for k in 1..=n {
            let t = k as f64 / n as f64;
            let u = 1.0 - t;
            self.ring.push([0, 1].map(|i| {
                u * u * u * a[i] + 3.0 * u * u * t * b[i] + 3.0 * u * t * t * c[i] + t * t * t * d[i]
            }));
        }
    }
    fn close(&mut self) {
        self.finish();
    }
}

fn right_to_left(c: char) -> bool {
    matches!(c as u32, 0x0590..=0x08FF | 0xFB1D..=0xFDFF | 0xFE70..=0xFEFF | 0x10800..=0x10FFF | 0x1E800..=0x1EFFF)
}

type Set = (Vec<Vec<[f64; 2]>>, Vec<f64>, f64);
type Outlined<'py> = (Vec<Bound<'py, PyArray2<f64>>>, Vec<f64>, f64);

/// Outlines of ``text`` in em units, baseline of line k at -k x ``line_spacing``: (rings, line widths, cap height).
/// None when Qt has to set the text: a letter this font does not have, or right-to-left writing.
#[pyfunction]
pub fn outline_text<'py>(
    py: Python<'py>, path: PathBuf, index: u32, text: &str, letter_spacing: f64, line_spacing: f64, tolerance: f64,
) -> PyResult<Option<Outlined<'py>>> {
    let set = py.detach(|| -> Result<Option<Set>, String> {
        if text.chars().any(right_to_left) {
            return Ok(None);
        }
        let data = map(&path).ok_or("The font file cannot be read.")?;
        let face = rustybuzz::Face::from_slice(&data, index).ok_or("The font file is damaged.")?;
        let em = face.units_per_em() as f64;
        let cap = face
            .glyph_index('H')
            .filter(|g| g.0 != 0)
            .and_then(|g| face.glyph_bounding_box(g))
            .map(|b| b.y_max as f64 / em)
            .filter(|h| *h > 0.0)
            .unwrap_or(0.7);
        let mut pen = Pen { rings: Vec::new(), ring: Vec::new(), origin: (0.0, 0.0), tolerance: tolerance.max(1e-6) * em };
        let mut widths = Vec::new();
        for (row, line) in text.split('\n').enumerate() {
            let mut buffer = UnicodeBuffer::new();
            buffer.push_str(line);
            buffer.guess_segment_properties();
            let glyphs = rustybuzz::shape(&face, &[], buffer);
            let (mut x, base) = (0.0, -(row as f64) * line_spacing * em);
            let last = glyphs.len().saturating_sub(1);
            for (i, (info, pos)) in glyphs.glyph_infos().iter().zip(glyphs.glyph_positions()).enumerate() {
                if info.glyph_id == 0 {
                    return Ok(None);
                }
                pen.origin = (x + pos.x_offset as f64, base + pos.y_offset as f64);
                face.outline_glyph(GlyphId(info.glyph_id as u16), &mut pen);
                pen.finish();
                x += pos.x_advance as f64 + if i < last { letter_spacing * em } else { 0.0 };
            }
            widths.push(x / em);
        }
        for p in pen.rings.iter_mut().flatten() {
            *p = p.map(|v| v / em);
        }
        Ok(Some((pen.rings, widths, cap)))
    });
    let Some((rings, widths, cap)) = set.map_err(PyValueError::new_err)? else { return Ok(None) };
    let rings = rings
        .into_iter()
        .map(|ring| {
            let n = ring.len();
            ring.into_flattened().into_pyarray(py).reshape([n, 2])
        })
        .collect::<PyResult<Vec<_>>>()?;
    Ok(Some((rings, widths, cap)))
}
