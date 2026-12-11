//! Screens a whole program for moves the motion guard refuses. The rules, sampling and arithmetic are those of
//! motion_guard.py; only the moves found here are then checked (and worded) by the Python reference.
use std::collections::HashMap;

use pyo3::prelude::*;
use rayon::prelude::*;

type Vec3 = [f64; 3];

/// (radius, below_tip, height, cutting_length, z_min)
type Tool = (f64, f64, f64, f64, f64);
/// (min, max, margin_min, margin_max, released_min, released_max) for X, Y and Z
type Axis = (f64, f64, f64, f64, bool, bool);
/// (low corner, high corner, is stock or part)
type Solid = (Vec3, Vec3, bool);
/// (line, start, end, motion, tool)
type Flagged = (usize, Vec3, Vec3, u8, usize);

struct Move {
    line: usize,
    start: Vec3,
    end: Vec3,
    motion: u8,
    tool: usize,
}

struct Words {
    values: [Option<f64>; 26],
    codes: Vec<f64>,
}

/// Letters followed by a number, as the pattern `([A-Z])\s*([-+]?(?:\d+\.?\d*|\.\d+))` finds them.
fn words(text: &[u8]) -> Words {
    let mut out = Words { values: [None; 26], codes: Vec::new() };
    let mut i = 0;
    while i < text.len() {
        let letter = text[i];
        i += 1;
        if !letter.is_ascii_uppercase() {
            continue;
        }
        let mut j = i;
        while j < text.len() && (text[j].is_ascii_whitespace() || text[j] == 0x0b || (0x1c..=0x1f).contains(&text[j])) {
            j += 1;
        }
        let from = j;
        if j < text.len() && (text[j] == b'-' || text[j] == b'+') {
            j += 1;
        }
        let digits = j;
        while j < text.len() && text[j].is_ascii_digit() {
            j += 1;
        }
        if j > digits {
            if j < text.len() && text[j] == b'.' {
                j += 1;
                while j < text.len() && text[j].is_ascii_digit() {
                    j += 1;
                }
            }
        } else if j + 1 < text.len() && text[j] == b'.' && text[j + 1].is_ascii_digit() {
            j += 1;
            while j < text.len() && text[j].is_ascii_digit() {
                j += 1;
            }
        } else {
            continue;
        }
        let Some(value) = std::str::from_utf8(&text[from..j]).ok().and_then(|s| s.parse::<f64>().ok()) else { continue };
        i = j;
        match letter {
            b'G' => out.codes.push(value),
            b'M' => {}
            _ => out.values[(letter - b'A') as usize] = Some(value),
        }
    }
    out
}

/// The line without comments, trimmed, in capitals.
fn strip(raw: &str, out: &mut Vec<u8>) {
    out.clear();
    let bytes = raw.as_bytes();
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] == b'(' {
            if let Some(end) = bytes[i + 1..].iter().position(|b| *b == b')') {
                i += end + 2;
                continue;
            }
        }
        out.push(bytes[i].to_ascii_uppercase());
        i += 1;
    }
    if let Some(end) = out.iter().position(|b| *b == b';') {
        out.truncate(end);
    }
    let from = out.iter().position(|b| !b.is_ascii_whitespace()).unwrap_or(out.len());
    out.drain(..from);
    while out.last().is_some_and(|b| b.is_ascii_whitespace()) {
        out.pop();
    }
}

/// A letter, digit or underscore (bytes of other alphabets count as letters, as in Python).
fn in_word(b: u8) -> bool {
    b.is_ascii_alphanumeric() || b == b'_' || b >= 0x80
}

/// `\bT(\d+)\s*M0?6\b` anywhere in the line, comments included.
fn tool_number(raw: &[u8]) -> Option<u64> {
    for at in 0..raw.len() {
        if raw[at] | 0x20 != b't' || (at > 0 && in_word(raw[at - 1])) {
            continue;
        }
        let mut j = at + 1;
        while j < raw.len() && raw[j].is_ascii_digit() {
            j += 1;
        }
        if j == at + 1 {
            continue;
        }
        let number = std::str::from_utf8(&raw[at + 1..j]).ok().and_then(|s| s.parse().ok());
        while j < raw.len() && raw[j].is_ascii_whitespace() {
            j += 1;
        }
        if j < raw.len() && raw[j] | 0x20 == b'm' {
            let rest = &raw[j + 1..];
            let digits = if rest.first() == Some(&b'0') { 2 } else { 1 };
            if rest.get(digits - 1) == Some(&b'6') && !rest.get(digits).is_some_and(|b| in_word(*b)) {
                return number;
            }
        }
    }
    None
}

/// `Change tool:\s*([^)]+)\)`
fn tool_name(raw: &str) -> Option<&str> {
    let at = raw.find("Change tool:")? + "Change tool:".len();
    let end = raw[at..].find(')')?;
    (end > 0).then(|| raw[at..at + end].trim())
}

fn arc(start: Vec3, end: Vec3, w: &Words, clockwise: bool, scale: f64) -> Vec<Vec3> {
    let (sx, sy, sz) = (start[0], start[1], start[2]);
    let (ex, ey, ez) = (end[0], end[1], end[2]);
    let word = |c: u8| w.values[(c - b'A') as usize];
    let (cx, cy);
    if let Some(r) = word(b'R') {
        let r = r * scale;
        let (dx, dy) = (ex - sx, ey - sy);
        let d = dx.hypot(dy);
        if d == 0.0 || r.abs() < d / 2.0 {
            return vec![end];
        }
        let h = (r * r - (d / 2.0) * (d / 2.0)).max(0.0).sqrt();
        let sign = if clockwise { -1.0 } else { 1.0 } * if r > 0.0 { 1.0 } else { -1.0 };
        cx = (sx + ex) / 2.0 - sign * h * dy / d;
        cy = (sy + ey) / 2.0 + sign * h * dx / d;
    } else {
        cx = sx + word(b'I').unwrap_or(0.0) * scale;
        cy = sy + word(b'J').unwrap_or(0.0) * scale;
    }
    let radius = (sx - cx).hypot(sy - cy);
    let (a0, a1) = ((sy - cy).atan2(sx - cx), (ey - cy).atan2(ex - cx));
    let mut sweep = a1 - a0;
    let turn = 2.0 * std::f64::consts::PI;
    if clockwise && sweep >= 0.0 {
        sweep -= turn;
    } else if !clockwise && sweep <= 0.0 {
        sweep += turn;
    }
    let n = ((sweep.abs() * radius.max(1.0) / 2.0) as i64).max(4);
    (1..=n)
        .map(|k| {
            let a = a0 + sweep * k as f64 / n as f64;
            [cx + radius * a.cos(), cy + radius * a.sin(), sz + (ez - sz) * k as f64 / n as f64]
        })
        .collect()
}

fn hits(tip: Vec3, radius: f64, below: f64, height: f64, lo: &Vec3, hi: &Vec3) -> bool {
    if tip[2] + height < lo[2] || tip[2] - below > hi[2] {
        return false;
    }
    let dx = (lo[0] - tip[0]).max(0.0).max(tip[0] - hi[0]);
    let dy = (lo[1] - tip[1]).max(0.0).max(tip[1] - hi[1]);
    dx * dx + dy * dy < radius * radius
}

fn refused(m: &Move, tools: &[Tool], axes: &Option<[Axis; 3]>, solids: &[Solid]) -> bool {
    let (radius, below, height, cutting_length, z_min) = tools[m.tool];
    if let Some(axes) = axes {
        // along a straight move the limits are reached at its end, if at all
        for (i, &(min, max, margin_min, margin_max, released_min, released_max)) in axes.iter().enumerate() {
            let at = m.end[i];
            let low = if i == 2 { at - below } else { at };
            let min = if i == 2 { z_min } else { min };
            let from_min = at >= m.start[i] - 1e-9;
            let from_max = at <= m.start[i] + 1e-9;
            if (low <= min && !from_min) || (at >= max && !from_max) {
                return true;
            }
            if (!released_min && !from_min && low < min + margin_min) || (!released_max && !from_max && at > max - margin_max) {
                return true;
            }
        }
    }
    let cutting = m.motion >= 1;
    let length = ((m.start[0] - m.end[0]).powi(2) + (m.start[1] - m.end[1]).powi(2) + (m.start[2] - m.end[2]).powi(2)).sqrt();
    let n = (length / (radius / 2.0).max(0.1)).ceil().max(1.0) as i64;
    let low = |i: usize| m.start[i].min(m.end[i]);
    let high = |i: usize| m.start[i].max(m.end[i]);
    solids.iter().any(|(lo, hi, stock)| {
        let (lift, below, height) = if *stock && cutting {
            (cutting_length, 0.0, (height - cutting_length).max(0.0))
        } else {
            (0.0, below, height)
        };
        if *stock && cutting && height <= 0.0 {
            return false;
        }
        let pad = radius + 1e-6;
        if low(0) - pad > hi[0] || high(0) + pad < lo[0] || low(1) - pad > hi[1] || high(1) + pad < lo[1]
            || low(2) + lift - below - 1e-6 > hi[2] || high(2) + lift + height + 1e-6 < lo[2]
        {
            return false;
        }
        (0..=n).any(|k| {
            let p = |i: usize| m.start[i] + (m.end[i] - m.start[i]) * k as f64 / n as f64;
            hits([p(0), p(1), p(2) + lift], radius, below, height, lo, hi)
        })
    })
}

/// The moves of ``lines`` that break a limit or touch a solid: (line, start, end, G0-G3 number, tool index).
/// None when a line needs the Python reader (text outside ASCII). Stops after the line that reaches ``stop_after`` moves.
#[pyfunction]
#[pyo3(signature = (lines, tools, tool, by_number, by_name, axes, solids, position, offsets, modal, stop_after))]
#[allow(clippy::too_many_arguments)]
pub fn screen_program(
    py: Python<'_>, lines: Vec<String>, tools: Vec<Tool>, tool: usize, by_number: HashMap<u64, usize>,
    by_name: HashMap<String, usize>, axes: Option<[Axis; 3]>, solids: Vec<Solid>, position: Vec3,
    offsets: Vec<(f64, Vec3)>, modal: (u8, bool, bool, f64), stop_after: usize,
) -> Option<Vec<Flagged>> {
    py.detach(|| {
        let (mut motion, mut relative, mut inches, mut wcs) = modal;
        let mut at = position;
        let mut tool = tool;
        let offset = |code: f64| {
            let find = |c: f64| offsets.iter().find(|o| o.0 == c).map(|o| o.1);
            find(code).or_else(|| find(54.0)).unwrap_or([0.0; 3])
        };
        let mut moves: Vec<Move> = Vec::with_capacity(lines.len());
        let mut text: Vec<u8> = Vec::new();
        for (number, raw) in lines.iter().enumerate() {
            if !by_number.is_empty() {
                if let Some(next) = tool_number(raw.as_bytes()).and_then(|n| by_number.get(&n)) {
                    tool = *next;
                }
            }
            if !by_name.is_empty() {
                if let Some(next) = tool_name(raw).and_then(|n| by_name.get(n)) {
                    tool = *next;
                }
            }
            strip(raw, &mut text);
            if !text.is_ascii() {
                return None;
            }
            let jog = text.starts_with(b"$J=");
            if text.is_empty() || text[0] == b'%' || (text[0] == b'$' && !jog) {
                continue;
            }
            let w = words(if jog { &text[3..] } else { &text });
            let before = (motion, relative, inches, wcs);
            let (mut machine, mut elsewhere) = (false, false);
            for &g in &w.codes {
                match g {
                    0.0 | 1.0 | 2.0 | 3.0 => motion = g as u8,
                    90.0 | 91.0 => relative = g == 91.0,
                    20.0 | 21.0 => inches = g == 20.0,
                    54.0 | 55.0 | 56.0 | 57.0 | 58.0 | 59.0 => wcs = g,
                    53.0 => machine = true,
                    28.0 | 30.0 | 92.0 | 10.0 => elsewhere = true,
                    _ => {}
                }
            }
            let xyz = [w.values[23], w.values[24], w.values[25]];
            if elsewhere || xyz.iter().all(Option::is_none) {
                // as the reference: a jog without a target leaves its modal words behind
                continue;
            }
            let scale = if inches { 25.4 } else { 1.0 };
            let zero = offset(wcs);
            let mut end = at;
            for i in 0..3 {
                if let Some(v) = xyz[i] {
                    let v = v * scale;
                    end[i] = if machine { v } else if relative { at[i] + v } else { v + zero[i] };
                }
            }
            if motion >= 2 && !jog {
                let mut from = at;
                for p in arc(at, end, &w, motion == 2, scale) {
                    moves.push(Move { line: number + 1, start: from, end: p, motion, tool });
                    from = p;
                }
            } else {
                moves.push(Move { line: number + 1, start: at, end, motion: if jog { 1 } else { motion }, tool });
            }
            at = end;
            if jog {
                (motion, relative, inches, wcs) = before;
            }
        }
        let mut found: Vec<usize> = moves
            .par_iter()
            .enumerate()
            .with_min_len(2048)
            .filter(|(_, m)| refused(m, &tools, &axes, &solids))
            .map(|(i, _)| i)
            .collect();
        if found.len() > stop_after {
            let last = moves[found[stop_after.max(1) - 1]].line;
            found.retain(|i| moves[*i].line <= last);
        }
        Some(found.into_iter().map(|i| {
            let m = &moves[i];
            (m.line, m.start, m.end, m.motion, m.tool)
        }).collect())
    })
}
