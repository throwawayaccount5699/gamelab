//! What must be known of a function before it can be written: live code, jump targets, live registers, captured registers.
use crate::op::{reads, successors, writes, Ins, Regs};
use crate::parse::Proto;
use std::collections::{BTreeMap, BTreeSet};

/// Registers kept as locals; the rest go to a table (LuaJIT allows 200 locals, and expressions need registers as well).
pub const MAX_LOCALS: usize = 130;
/// Upvalues passed one by one; a closure with more gets one table with all of them (LuaJIT allows 60).
pub const MAX_UPVALUES: usize = 40;
/// Instructions a piece, of a function that is split (LuaJIT allows 65,535 constants, and jumps over 32,767 instructions).
pub const PIECE: usize = 6000;

/// How inner functions share a register of the function around them.
#[derive(Clone, Copy, PartialEq)]
pub enum Capture {
    /// Nothing assigns it once it is captured: each closure gets a copy, which LuaJIT can keep in a register.
    Value,
    /// It lives as long as the function: inner functions name the local itself.
    Native,
    /// A loop makes a new variable in the same register: the value lives in a table `b<register>` of one item while it is shared.
    Box,
}

pub struct Analysis {
    /// Instructions that can be reached.
    pub live: Vec<bool>,
    /// Instructions that a jump goes to.
    pub targets: BTreeSet<usize>,
    /// Registers that are still needed after an instruction.
    pub live_out: Vec<Regs>,
    pub captures: BTreeMap<usize, Capture>,
    /// Boxed registers that may be shared before an instruction.
    pub shared: Vec<Vec<usize>>,
    /// Too long for one LuaJIT function.
    pub split: bool,
}

/// Which upvalues a function or its inner functions assign.
fn assigned_upvalues(p: &Proto) -> Vec<bool> {
    let mut assigned = vec![false; p.upvalues.len()];
    for i in p.code.iter().map(|&w| Ins(w)) {
        if i.name() == "SETUPVAL" {
            assigned[i.b()] = true;
        }
    }
    for c in &p.protos {
        for (u, set) in c.upvalues.iter().zip(assigned_upvalues(c)) {
            if set && !u.in_stack {
                assigned[u.index] = true;
            }
        }
    }
    assigned
}

fn live_registers(p: &Proto, live: &[bool]) -> Vec<Regs> {
    let n = p.code.len();
    let mut live_in = vec![Regs::default(); n];
    let mut live_out = live_in.clone();
    let mut again = true;
    while again {
        again = false;
        for x in (0..n).rev().filter(|&x| live[x]) {
            let i = Ins(p.code[x]);
            let mut out = Regs::default();
            for t in successors(&p.code, x) {
                out.extend(&live_in[t]);
            }
            let mut before = out;
            let (from, to) = writes(i, p.maxstack);
            (from..to).for_each(|r| before.remove(r));
            reads(i, p.maxstack).0.into_iter().for_each(|r| before.insert(r));
            if i.name() == "CLOSURE" {
                for u in p.protos[i.bx()].upvalues.iter().filter(|u| u.in_stack) {
                    before.insert(u.index);
                }
            }
            again |= out != live_out[x] || before != live_in[x];
            live_out[x] = out;
            live_in[x] = before;
        }
    }
    live_out
}

pub fn analyse(p: &Proto) -> Analysis {
    let n = p.code.len();
    // Follow the code from its start, with the captured registers that may be shared before each instruction.
    let mut open: Vec<Option<BTreeSet<usize>>> = vec![None; n];
    open[0] = Some(BTreeSet::new());
    let mut assigned = BTreeSet::new(); // written while shared
    let mut closed: BTreeSet<usize> = BTreeSet::new(); // the variable ends before the function does
    let mut targets = BTreeSet::new();
    let mut todo = vec![0];
    while let Some(x) = todo.pop() {
        let i = Ins(p.code[x]);
        let mut now = open[x].clone().unwrap();
        let (from, to) = writes(i, p.maxstack);
        assigned.extend(now.range(from..to.max(from)));
        match i.name() {
            "CLOSURE" => {
                let c = &p.protos[i.bx()];
                for (u, set) in c.upvalues.iter().zip(assigned_upvalues(c)).filter(|(u, _)| u.in_stack) {
                    now.insert(u.index);
                    if set {
                        assigned.insert(u.index);
                    }
                }
            }
            "CLOSE" => {
                closed.extend(now.range(i.a()..));
                now.retain(|&r| r < i.a());
            }
            _ => {}
        }
        let next = successors(&p.code, x);
        if i.is_test() || matches!(i.name(), "JMP" | "LFALSESKIP") {
            targets.insert(*next.last().unwrap());
        }
        for t in next {
            match &mut open[t] {
                None => {
                    open[t] = Some(now.clone());
                    todo.push(t);
                }
                Some(have) => {
                    let before = have.len();
                    have.extend(&now);
                    if have.len() != before {
                        todo.push(t);
                    }
                }
            }
        }
    }
    let split = n > 2 * PIECE;
    let in_packed_closure = |r: usize| {
        let packed = p.protos.iter().filter(|c| c.upvalues.len() > MAX_UPVALUES);
        packed.flat_map(|c| &c.upvalues).any(|u| u.in_stack && u.index == r)
    };
    let how = |r: usize| {
        if !assigned.contains(&r) {
            Capture::Value
        } else if !closed.contains(&r) && r < MAX_LOCALS && !split && !in_packed_closure(r) {
            Capture::Native
        } else {
            Capture::Box
        }
    };
    let captured = p.protos.iter().flat_map(|c| &c.upvalues).filter(|u| u.in_stack).map(|u| u.index);
    let captures: BTreeMap<usize, Capture> = captured.map(|r| (r, how(r))).collect();
    let boxed = |r: &usize| captures[r] == Capture::Box;
    let shared = open.iter().map(|s| s.iter().flatten().copied().filter(boxed).collect()).collect();
    let live: Vec<bool> = open.iter().map(Option::is_some).collect();
    let live_out = live_registers(p, &live);
    Analysis { live, targets, live_out, captures, shared, split }
}
