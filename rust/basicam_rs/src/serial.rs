//! GRBL / grblHAL / FluidNC serial engine on its own thread: character counting, status polling, real-time bytes
//! ahead of everything else, and a feed hold of its own when the spindle load leaves the limits Python set.
//!
//! Rules that keep buffered streaming as safe as send-and-wait:
//! - a hold point (tool change, single block) is reached only when every earlier line is acknowledged;
//! - lines that make the controller use its EEPROM travel alone (it can lose serial data meanwhile);
//! - an `error:` with lines still in the controller's buffer sends a feed hold at once and, when the machine stands
//!   still, a soft reset, so nothing after the faulty line runs.
use std::collections::VecDeque;
use std::io;
use std::sync::{Arc, Mutex, MutexGuard};
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant};

use crossbeam_channel::{unbounded, Receiver, Sender, TryRecvError};
use pyo3::exceptions::{PyOSError, PyRuntimeError};
use pyo3::prelude::*;
use pyo3::types::PyDict;

const POLL: Duration = Duration::from_millis(125); // 8 Hz while a program runs
const IDLE_SLEEP: Duration = Duration::from_millis(1);
const STREAM_SLEEP: Duration = Duration::from_micros(400);
const FLUSH_TIMEOUT: Duration = Duration::from_secs(2);

trait Link: Send {
    /// What has arrived, without waiting.
    fn read(&mut self, into: &mut Vec<u8>) -> io::Result<()>;
    fn write(&mut self, bytes: &[u8]) -> io::Result<()>;
}

struct Port(Box<dyn serialport::SerialPort>);

impl Link for Port {
    fn read(&mut self, into: &mut Vec<u8>) -> io::Result<()> {
        let waiting = self.0.bytes_to_read()? as usize;
        if waiting > 0 {
            let from = into.len();
            into.resize(from + waiting, 0);
            let got = io::Read::read(&mut self.0, &mut into[from..]);
            into.truncate(from + *got.as_ref().unwrap_or(&0));
            got?;
        }
        Ok(())
    }
    fn write(&mut self, bytes: &[u8]) -> io::Result<()> {
        io::Write::write_all(&mut self.0, bytes)
    }
}

// ------------------------------------------------------------------ simulated controller (tests)
#[derive(Default, Clone)]
struct SimReport {
    executed: Vec<String>,
    most_buffered: usize,
    overflowed: bool,
    starved: usize,
    resets: usize,
    hold_at: Option<Instant>,
    spike_at: Option<Instant>,
}

/// A GRBL stand-in: a 128 byte receive buffer, one line per ``line_time``, `?`, `!`, `~` and Ctrl-X.
struct Sim {
    buffer: VecDeque<u8>,
    out: Vec<u8>,
    line_time: Duration,
    next: Instant,
    holding: bool,
    error_on: Option<usize>,
    spike_after: Option<usize>,
    load: f64,
    taken: usize,
    last_number: u64,
    report: Arc<Mutex<SimReport>>,
}

const SIM_BUFFER: usize = 128;

impl Sim {
    fn advance(&mut self) {
        let now = Instant::now();
        let shared = self.report.clone();
        let mut report = shared.lock().unwrap();
        while !self.holding && now >= self.next {
            let Some(end) = self.buffer.iter().position(|b| *b == b'\n') else {
                if self.taken > 0 {
                    report.starved += 1;
                }
                self.next = now;
                return;
            };
            let line: Vec<u8> = self.buffer.drain(..=end).collect();
            let text = String::from_utf8_lossy(&line).trim().to_string();
            if let Some(n) = text.strip_prefix('N').and_then(|t| t.split(' ').next()).and_then(|t| t.parse().ok()) {
                self.last_number = n;
            }
            if self.error_on == Some(self.taken) {
                self.out.extend_from_slice(b"error:20\r\n");
            } else {
                self.out.extend_from_slice(b"ok\r\n");
                report.executed.push(text);
            }
            self.taken += 1;
            if self.spike_after == Some(self.taken) {
                self.load = 95.0;
                let status = self.status();
                report.spike_at = Some(now);
                self.out.extend_from_slice(status.as_bytes());
            }
            self.next += self.line_time;
        }
    }

    fn status(&self) -> String {
        let state = if self.holding {
            "Hold:0"
        } else if self.buffer.is_empty() {
            "Idle"
        } else {
            "Run"
        };
        format!("<{state}|MPos:0.000,0.000,0.000|FS:500,10000|Ln:{}|Ld:{:.1}>\r\n", self.last_number, self.load)
    }
}

impl Link for Sim {
    fn read(&mut self, into: &mut Vec<u8>) -> io::Result<()> {
        self.advance();
        into.append(&mut self.out);
        Ok(())
    }
    fn write(&mut self, bytes: &[u8]) -> io::Result<()> {
        self.advance();
        for b in bytes {
            match b {
                b'?' => {
                    let status = self.status();
                    self.out.extend_from_slice(status.as_bytes());
                }
                b'!' => {
                    self.holding = true;
                    self.report.lock().unwrap().hold_at.get_or_insert_with(Instant::now);
                }
                b'~' => {
                    self.holding = false;
                    self.next = Instant::now();
                }
                0x18 => {
                    self.buffer.clear();
                    self.holding = false;
                    self.report.lock().unwrap().resets += 1;
                    self.out.extend_from_slice(b"\r\nGrbl 1.1h ['$' for help]\r\n");
                }
                0x80..=0xff => {}
                _ => self.buffer.push_back(*b),
            }
        }
        let mut report = self.report.lock().unwrap();
        report.most_buffered = report.most_buffered.max(self.buffer.len());
        report.overflowed |= self.buffer.len() > SIM_BUFFER;
        Ok(())
    }
}

// ------------------------------------------------------------------ engine
#[derive(Clone)]
struct Limits {
    floor: f64,
    ceiling: f64,
    stall: f64,
    strikes: u32,
}

struct Program {
    lines: Vec<Option<Vec<u8>>>, // None: blank or comment
    hold: Vec<bool>,             // stop before this line until released
    motion: Vec<bool>,           // a motion block (single block)
    feed: Vec<bool>,             // the modal motion here is a feed (load limits)
    alone: Vec<bool>,            // nothing else may be in the buffer (EEPROM)
    buffer: usize,
}

enum Cmd {
    Line(Vec<u8>, Instant),
    Start(Box<Program>),
    Replace(Vec<(usize, Vec<u8>)>),
    Release(bool),
    SingleBlock(bool),
    Limits(Option<Limits>),
    Stop,
    Close,
}

#[derive(Clone, Copy, PartialEq)]
enum Owner {
    Program(usize),
    /// a program line whose program has ended: its answer is dropped
    Gone,
    Other,
}

#[derive(Default)]
struct Shared {
    lines: Vec<String>,
    raw: Vec<u8>,
    sent: Vec<(usize, String)>,
    index: usize,
    held_at: Option<usize>,
    done: Option<bool>,
    error: String,
    failure: Option<String>,
    tripped: bool,
    realtime_us: f64,
}

struct Engine {
    link: Box<dyn Link>,
    shared: Arc<Mutex<Shared>>,
    realtime: Receiver<(u8, Instant)>,
    commands: Receiver<Cmd>,
    incoming: Vec<u8>,
    flying: VecDeque<(Owner, usize)>,
    others: VecDeque<Vec<u8>>,
    program: Option<Program>,
    next: usize,
    released: Option<usize>,
    skip: Option<usize>,
    single: bool,
    limits: Option<Limits>,
    strikes: u32,
    flush: Option<Instant>,
    polled: Instant,
    reset_at: Option<Instant>,
}

fn number(text: &str) -> Option<f64> {
    text.trim().parse().ok()
}

impl Engine {
    fn shared(&self) -> MutexGuard<'_, Shared> {
        self.shared.lock().unwrap_or_else(|e| e.into_inner())
    }

    fn run(mut self) {
        loop {
            match self.step() {
                Ok(true) => {}
                Ok(false) => return,
                Err(error) => {
                    let mut s = self.shared();
                    if s.done.is_none() && self.program.is_some() {
                        s.done = Some(false);
                        s.error = error.to_string();
                    }
                    s.failure = Some(error.to_string());
                    return;
                }
            }
            thread::sleep(if self.program.is_some() || self.flush.is_some() { STREAM_SLEEP } else { IDLE_SLEEP });
        }
    }

    fn step(&mut self) -> io::Result<bool> {
        self.send_realtime()?;
        loop {
            match self.commands.try_recv() {
                Ok(Cmd::Close) | Err(TryRecvError::Disconnected) => return Ok(false),
                Ok(command) => self.command(command),
                Err(TryRecvError::Empty) => break,
            }
        }
        let from = self.incoming.len();
        self.link.read(&mut self.incoming)?;
        if self.incoming.len() > from {
            {
                let mut s = self.shared();
                s.raw.extend_from_slice(&self.incoming[from..]);
                let extra = s.raw.len().saturating_sub(4096);
                s.raw.drain(..extra);
            }
            while let Some(end) = self.incoming.iter().position(|b| *b == b'\n') {
                let line: Vec<u8> = self.incoming.drain(..=end).collect();
                let text: String = line.iter().map(|b| if b.is_ascii() { *b as char } else { '\u{fffd}' }).collect();
                let text = text.trim();
                if !text.is_empty() {
                    self.received(text)?;
                }
            }
        }
        if self.flush.is_some_and(|since| since.elapsed() > FLUSH_TIMEOUT) {
            self.reset()?; // the hold was never confirmed: stop for certain
        }
        if (self.program.is_some() || self.flush.is_some()) && self.polled.elapsed() >= POLL {
            self.polled = Instant::now();
            self.link.write(b"?")?;
        }
        self.fill()?;
        Ok(true)
    }

    fn send_realtime(&mut self) -> io::Result<()> {
        while let Ok((byte, asked)) = self.realtime.try_recv() {
            self.link.write(&[byte])?;
            let took = asked.elapsed().as_secs_f64() * 1e6;
            if byte == 0x18 {
                self.reset_at = Some(asked);
                self.cleared();
            }
            let mut s = self.shared();
            s.realtime_us = s.realtime_us.max(took);
        }
        Ok(())
    }

    /// The controller dropped its buffer (soft reset, alarm or restart).
    fn cleared(&mut self) {
        self.flying.clear();
        self.others.clear();
        self.flush = None;
        if self.program.take().is_some() {
            self.shared().done.get_or_insert(false);
        }
    }

    fn reset(&mut self) -> io::Result<()> {
        self.link.write(&[0x18])?;
        self.cleared();
        Ok(())
    }

    fn end(&mut self, finished: bool, error: &str) {
        if self.program.take().is_none() {
            return;
        }
        for (owner, _) in self.flying.iter_mut() {
            if matches!(owner, Owner::Program(_)) {
                *owner = Owner::Gone;
            }
        }
        let mut s = self.shared();
        if s.done.is_none() {
            s.done = Some(finished);
            s.error = error.to_string();
        }
        s.held_at = None;
    }

    fn command(&mut self, command: Cmd) {
        match command {
            // a line asked for before the reset must not run after it
            Cmd::Line(_, asked) if self.reset_at.is_some_and(|reset| asked < reset) => {}
            Cmd::Line(bytes, _) => self.others.push_back(bytes),
            Cmd::Start(program) => {
                self.next = 0;
                self.released = None;
                self.skip = None;
                self.strikes = 0;
                self.program = Some(*program);
            }
            Cmd::Replace(lines) => {
                let next = self.next;
                if let Some(p) = self.program.as_mut() {
                    for (i, bytes) in lines {
                        if i >= next && i < p.lines.len() {
                            p.lines[i] = Some(bytes);
                        }
                    }
                }
            }
            Cmd::Release(skip) => {
                let held = self.shared().held_at.take();
                if let Some(held) = held {
                    self.released = Some(held);
                    self.skip = skip.then_some(held);
                }
            }
            Cmd::SingleBlock(on) => self.single = on,
            Cmd::Limits(limits) => self.limits = limits,
            Cmd::Stop => self.end(false, ""),
            Cmd::Close => {}
        }
    }

    fn program_line_flying(&self) -> Option<usize> {
        self.flying.iter().find_map(|f| match f.0 {
            Owner::Program(i) => Some(i),
            _ => None,
        })
    }

    fn received(&mut self, text: &str) -> io::Result<()> {
        let low = text.to_ascii_lowercase();
        let mut show = true;
        if low == "ok" || low.starts_with("error") {
            match self.flying.pop_front().map(|f| f.0) {
                Some(Owner::Program(i)) if low == "ok" => {
                    let index = self.program_line_flying().unwrap_or(self.next.max(i + 1));
                    self.shared().index = index;
                }
                Some(Owner::Program(i)) => {
                    self.shared().index = i;
                    let buffered = self.program_line_flying().is_some();
                    self.end(false, text);
                    if buffered {
                        self.link.write(b"!")?;
                        self.flush = Some(Instant::now());
                    }
                }
                Some(Owner::Gone) => show = false,
                _ => {}
            }
        } else if low.starts_with("alarm") {
            self.end(false, text);
            self.cleared();
        } else if low.starts_with("grbl") && low.contains("help") {
            self.end(false, "The controller restarted.");
            self.cleared();
        } else if text.starts_with('<') && text.ends_with('>') {
            self.status(&text[1..text.len() - 1])?;
        }
        if show {
            self.shared().lines.push(text.to_string());
        }
        Ok(())
    }

    fn status(&mut self, report: &str) -> io::Result<()> {
        let mut fields = report.split('|');
        let state = fields.next().unwrap_or("").to_ascii_lowercase();
        if self.flush.is_some() && (state == "hold:0" || state == "idle") {
            return self.reset(); // standing still: the reset keeps the position and drops the buffered lines
        }
        let Some(limits) = self.limits.clone() else { return Ok(()) };
        let index = self.shared().index;
        let feeding = self.program.as_ref().is_some_and(|p| p.feed.get(index.min(p.feed.len() - 1)).copied() == Some(true));
        if state != "run" || !feeding {
            self.strikes = 0;
            return Ok(());
        }
        let (mut load, mut programmed, mut actual) = (None, None, None);
        for field in fields {
            match field.split_once(':') {
                Some(("Ld" | "SL", v)) => load = v.split(',').next().and_then(number),
                Some(("FS", v)) => {
                    let mut v = v.split(',').skip(1);
                    programmed = v.next().and_then(number);
                    actual = v.next().and_then(number);
                }
                _ => {}
            }
        }
        let stalled = matches!((programmed, actual), (Some(p), Some(a)) if p > 0.0 && a < p * limits.stall);
        if stalled || load.is_some_and(|l| l <= limits.floor || l >= limits.ceiling) {
            self.strikes += 1;
            if self.strikes == limits.strikes {
                self.link.write(b"!")?;
                self.shared().tripped = true;
            }
        } else {
            self.strikes = 0;
        }
        Ok(())
    }

    fn fill(&mut self) -> io::Result<()> {
        let used = |flying: &VecDeque<(Owner, usize)>| flying.iter().map(|f| f.1).sum::<usize>();
        // console lines, jogs and settings go out as they come; they are counted so that their ok is not taken
        // for the program's
        while let Some(bytes) = self.others.front() {
            let full = used(&self.flying);
            if self.program.as_ref().is_some_and(|p| full > 0 && full + bytes.len() > p.buffer) {
                return Ok(());
            }
            let bytes = self.others.pop_front().unwrap_or_default();
            self.link.write(&bytes)?;
            self.flying.push_back((Owner::Other, bytes.len()));
        }
        let Some(program) = self.program.as_ref() else { return Ok(()) };
        let mut out: Vec<u8> = Vec::new();
        let mut sent: Vec<(usize, String)> = Vec::new();
        let mut hold = None;
        let mut full = used(&self.flying);
        while self.next < program.lines.len() {
            let i = self.next;
            let Some(bytes) = program.lines[i].as_ref() else {
                self.next += 1;
                continue;
            };
            if self.skip == Some(i) {
                self.skip = None;
                self.released = None;
                self.next += 1;
                continue;
            }
            if self.released != Some(i) && (program.hold[i] || (self.single && program.motion[i])) {
                if self.flying.is_empty() {
                    hold = Some(i);
                }
                break;
            }
            let after_lone = matches!(self.flying.back(), Some((Owner::Program(k), _)) if program.alone[*k]);
            if full > 0 && (full + bytes.len() > program.buffer || program.alone[i] || after_lone) {
                break;
            }
            out.extend_from_slice(bytes);
            sent.push((i, String::from_utf8_lossy(bytes).trim_end().to_string()));
            full += bytes.len();
            self.flying.push_back((Owner::Program(i), bytes.len()));
            self.released = None;
            self.next += 1;
        }
        let at_end = self.next >= program.lines.len();
        if !out.is_empty() {
            self.link.write(&out)?;
        }
        let flying = self.program_line_flying().is_some();
        {
            let mut s = self.shared();
            s.sent.append(&mut sent);
            s.held_at = hold;
            if !flying {
                s.index = self.next;
            }
        }
        if at_end && !flying {
            self.end(true, "");
        }
        Ok(())
    }
}

// ------------------------------------------------------------------ Python side
#[pyclass(frozen)]
pub struct SerialEngine {
    shared: Arc<Mutex<Shared>>,
    realtime: Sender<(u8, Instant)>,
    commands: Sender<Cmd>,
    thread: Mutex<Option<JoinHandle<()>>>,
    sim: Option<Arc<Mutex<SimReport>>>,
}

impl SerialEngine {
    fn launch(link: Box<dyn Link>, sim: Option<Arc<Mutex<SimReport>>>) -> PyResult<SerialEngine> {
        let shared = Arc::new(Mutex::new(Shared::default()));
        let (realtime, realtime_in) = unbounded();
        let (commands, commands_in) = unbounded();
        let engine = Engine {
            link,
            shared: shared.clone(),
            realtime: realtime_in,
            commands: commands_in,
            incoming: Vec::new(),
            flying: VecDeque::new(),
            others: VecDeque::new(),
            program: None,
            next: 0,
            released: None,
            skip: None,
            single: false,
            limits: None,
            strikes: 0,
            flush: None,
            polled: Instant::now(),
            reset_at: None,
        };
        let thread = thread::Builder::new()
            .name("BasiCAM serial".into())
            .spawn(move || engine.run())
            .map_err(|e| PyRuntimeError::new_err(e.to_string()))?;
        Ok(SerialEngine { shared, realtime, commands, thread: Mutex::new(Some(thread)), sim })
    }

    fn state(&self) -> MutexGuard<'_, Shared> {
        self.shared.lock().unwrap_or_else(|e| e.into_inner())
    }

    fn check(&self) -> PyResult<()> {
        match &self.state().failure {
            Some(text) => Err(PyOSError::new_err(text.clone())),
            None => Ok(()),
        }
    }

    fn send(&self, command: Cmd) -> PyResult<()> {
        self.check()?;
        self.commands.send(command).map_err(|_| PyOSError::new_err("The serial engine has stopped."))
    }
}

#[pymethods]
impl SerialEngine {
    /// ``reset_on_open`` False keeps DTR and RTS low, so boards that reset on DTR keep running.
    #[new]
    fn new(py: Python<'_>, port: String, baudrate: u32, reset_on_open: bool) -> PyResult<SerialEngine> {
        let link = py
            .detach(|| -> Result<Port, serialport::Error> {
                let mut opened = serialport::new(&port, baudrate)
                    .timeout(Duration::from_millis(1000))
                    .dtr_on_open(reset_on_open)
                    .open()?;
                opened.write_request_to_send(reset_on_open)?;
                Ok(Port(opened))
            })
            .map_err(|e| PyOSError::new_err(format!("could not open port '{port}': {e}")))?;
        SerialEngine::launch(Box::new(link), None)
    }

    /// A simulated GRBL for tests; ``error_on``: the line (from 0) answered with error:20, ``spike_after``: lines
    /// before the spindle load jumps.
    #[staticmethod]
    #[pyo3(signature = (line_us, error_on=None, spike_after=None))]
    fn simulated(line_us: u64, error_on: Option<usize>, spike_after: Option<usize>) -> PyResult<SerialEngine> {
        let report = Arc::new(Mutex::new(SimReport::default()));
        let sim = Sim {
            buffer: VecDeque::new(),
            out: Vec::new(),
            line_time: Duration::from_micros(line_us),
            next: Instant::now(),
            holding: false,
            error_on,
            spike_after,
            load: 40.0,
            taken: 0,
            last_number: 0,
            report: report.clone(),
        };
        SerialEngine::launch(Box::new(sim), Some(report))
    }

    fn write_line(&self, line: &str) -> PyResult<()> {
        self.send(Cmd::Line([line.as_bytes(), b"\n"].concat(), Instant::now()))
    }

    fn write_realtime(&self, byte: u8) -> PyResult<()> {
        self.check()?;
        self.realtime.send((byte, Instant::now())).map_err(|_| PyOSError::new_err("The serial engine has stopped."))
    }

    fn read_lines(&self) -> PyResult<Vec<String>> {
        let lines = std::mem::take(&mut self.state().lines);
        if lines.is_empty() {
            self.check()?;
        }
        Ok(lines)
    }

    fn read_raw(&self) -> std::borrow::Cow<'static, [u8]> {
        std::mem::take(&mut self.state().raw).into()
    }

    /// ``lines``: what to send per program line (None: nothing). ``buffer``: bytes the controller can hold.
    #[allow(clippy::too_many_arguments)]
    fn start_program(
        &self, lines: Vec<Option<String>>, hold: Vec<bool>, motion: Vec<bool>, feed: Vec<bool>, alone: Vec<bool>,
        buffer: usize, single: bool,
    ) -> PyResult<()> {
        let n = lines.len();
        if [hold.len(), motion.len(), feed.len(), alone.len()] != [n; 4] {
            return Err(PyRuntimeError::new_err("The program tables differ in length."));
        }
        {
            let mut s = self.state();
            s.sent.clear();
            s.index = 0;
            s.held_at = None;
            s.done = if n == 0 { Some(true) } else { None };
            s.error.clear();
            s.tripped = false;
        }
        if n == 0 {
            return Ok(());
        }
        self.send(Cmd::SingleBlock(single))?;
        let lines = lines.into_iter().map(|l| l.map(|t| (t + "\n").into_bytes())).collect();
        self.send(Cmd::Start(Box::new(Program { lines, hold, motion, feed, alone, buffer })))
    }

    /// New text for lines that are not sent yet (a changed feed scale).
    fn replace_lines(&self, lines: Vec<(usize, String)>) -> PyResult<()> {
        self.send(Cmd::Replace(lines.into_iter().map(|(i, t)| (i, (t + "\n").into_bytes())).collect()))
    }

    fn release(&self, skip: bool) -> PyResult<()> {
        self.send(Cmd::Release(skip))
    }

    fn set_single_block(&self, on: bool) -> PyResult<()> {
        self.send(Cmd::SingleBlock(on))
    }

    /// The load (%) outside floor..ceiling, or an actual speed below stall x programmed, for ``strikes`` reports in a
    /// row during a feed move holds the feed at once. Call without values to switch it off.
    #[pyo3(signature = (floor=None, ceiling=None, stall=0.0, strikes=1))]
    fn set_load_limits(&self, floor: Option<f64>, ceiling: Option<f64>, stall: f64, strikes: u32) -> PyResult<()> {
        let limits = (floor.is_some() || ceiling.is_some() || stall > 0.0).then(|| Limits {
            floor: floor.unwrap_or(f64::MIN),
            ceiling: ceiling.unwrap_or(f64::MAX),
            stall,
            strikes: strikes.max(1),
        });
        self.send(Cmd::Limits(limits))
    }

    fn stop_program(&self) -> PyResult<()> {
        self.send(Cmd::Stop)
    }

    /// (first line not acknowledged, held line or None, True finished / False stopped / None running, error)
    fn progress(&self) -> (usize, Option<usize>, Option<bool>, String) {
        let s = self.state();
        (s.index, s.held_at, s.done, s.error.clone())
    }

    fn take_sent(&self) -> Vec<(usize, String)> {
        std::mem::take(&mut self.state().sent)
    }

    /// True once after the load limits stopped the feed.
    fn take_tripped(&self) -> bool {
        std::mem::take(&mut self.state().tripped)
    }

    /// Longest time (microseconds) a real-time byte waited before it was written.
    #[getter]
    fn realtime_latency_us(&self) -> f64 {
        self.state().realtime_us
    }

    #[getter]
    fn is_open(&self) -> bool {
        self.state().failure.is_none() && self.thread.lock().unwrap().as_ref().is_some_and(|t| !t.is_finished())
    }

    fn sim_report<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyDict>> {
        let out = PyDict::new(py);
        if let Some(sim) = &self.sim {
            let r = sim.lock().unwrap().clone();
            out.set_item("executed", r.executed)?;
            out.set_item("most_buffered", r.most_buffered)?;
            out.set_item("overflowed", r.overflowed)?;
            out.set_item("starved", r.starved)?;
            out.set_item("resets", r.resets)?;
            if let (Some(spike), Some(hold)) = (r.spike_at, r.hold_at) {
                out.set_item("spike_to_hold_us", hold.saturating_duration_since(spike).as_secs_f64() * 1e6)?;
            }
        }
        Ok(out)
    }

    fn close(&self, py: Python<'_>) {
        let _ = self.commands.send(Cmd::Close);
        let thread = self.thread.lock().unwrap().take();
        py.detach(|| {
            if let Some(thread) = thread {
                let _ = thread.join();
            }
        });
    }
}
