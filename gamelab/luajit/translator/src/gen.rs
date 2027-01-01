//! Functions and closures as Lua source; `body` writes what is in them.
use crate::analysis::{analyse, Analysis, Capture, MAX_LOCALS, MAX_UPVALUES, PIECE};
use crate::op::{successors, Ins};
use crate::parse::Proto;
use std::fmt::Write;

/// What the output calls where LuaJIT's own operators differ from Lua 5.4's. rt.lua defines them.
pub const HELPERS: &str = "mod,idiv,pow,T,band,bor,bxor,shl,shr,bnot,setlist,tnew,mulw,step";

/// How a function reaches one of its upvalues: by an expression, which may be a box (a table of one item).
#[derive(Clone)]
pub struct Upval {
    name: String,
    boxed: bool,
}

/// A function that is being written.
pub struct Function<'a> {
    pub p: &'a Proto,
    pub source: String,
    pub info: Analysis,
    id: usize,
    upvals: Vec<Upval>,
}

impl Function<'_> {
    /// The place of a register.
    pub fn reg(&self, n: usize) -> String {
        if self.info.split {
            format!("R[{n}]")
        } else if self.info.captures.get(&n) == Some(&Capture::Native) {
            format!("n{}_{n}", self.id) // inner functions use this name, so it is unique in the file
        } else if n < MAX_LOCALS {
            format!("r{n}")
        } else {
            format!("S[{n}]")
        }
    }

    pub fn regs(&self, from: usize, count: usize) -> String {
        (from..from + count).map(|r| self.reg(r)).collect::<Vec<_>>().join(",")
    }

    pub fn upval(&self, n: usize) -> String {
        let u = &self.upvals[n];
        if u.boxed { format!("{}[1]", u.name) } else { u.name.clone() }
    }

    /// For the message of a panic.
    pub fn place(&self) -> String {
        format!("{}:{}", self.source, self.p.line)
    }
}

/// Writes the functions of one file, numbered in their order.
pub struct Gen {
    id: usize,
}

/// A whole chunk: a function of the environment and the helpers that gives the main function.
pub fn translate(main: &Proto) -> String {
    let mut o = format!("local ENV,{HELPERS}=...\nreturn ");
    Gen { id: 0 }.function(main, vec![Upval { name: "ENV".into(), boxed: false }], "?", &mut o);
    o.push('\n');
    o
}

impl Gen {
    fn function(&mut self, p: &Proto, upvals: Vec<Upval>, source: &str, o: &mut String) {
        self.id += 1;
        let source = p.source.as_deref().unwrap_or(source).to_string();
        let f = Function { p, source, info: analyse(p), id: self.id, upvals };
        let split = f.info.split;
        let mut params: Vec<String> =
            (0..p.nparams).map(|x| if split { format!("p{x}") } else { f.reg(x) }).collect();
        if p.vararg {
            params.push("...".into());
        }
        write!(o, "function({})", params.join(",")).unwrap();
        if split {
            self.pieces(&f, o);
            o.push_str(" end");
            return;
        }
        let locals = p.maxstack.min(MAX_LOCALS);
        if locals > p.nparams {
            write!(o, " local {}", f.regs(p.nparams, locals - p.nparams)).unwrap();
        }
        if p.maxstack > MAX_LOCALS {
            o.push_str(" local S={}");
        }
        let boxes = boxes(&f);
        if !boxes.is_empty() {
            write!(o, " local {}", boxes.join(",")).unwrap();
        }
        o.push('\n');
        self.block(&f, 0, p.code.len(), o);
        o.push_str("end");
    }

    /// A function too long for LuaJIT: inner functions, called one after the other, over one table of registers. Only code in which no
    /// jump crosses a cut can be split so; the game's long functions are lists of assignments.
    fn pieces(&mut self, f: &Function, o: &mut String) {
        assert!(boxes(f).is_empty(), "boxed register in a split function {}", f.place());
        o.push_str(" local R={}");
        for x in 0..f.p.nparams {
            write!(o, " R[{x}]=p{x}").unwrap();
        }
        let code = &f.p.code;
        let crosses = |from: usize, to: usize| {
            (from..to).any(|x| f.info.live[x] && successors(code, x).iter().any(|&t| t > to || t < from))
        };
        let splits_pair = |to: usize| {
            let before = Ins(code[to - 1]);
            matches!(Ins(code[to]).name(), "EXTRAARG" | "MMBIN" | "MMBINI" | "MMBINK")
                || matches!(before.name(), "CALL" | "VARARG") && before.c() == 0
        };
        let varargs = if f.p.vararg { "..." } else { "" };
        let mut from = 0;
        while from < code.len() {
            let mut to = (from + PIECE).min(code.len());
            while to < code.len() && (crosses(from, to) || splits_pair(to)) {
                to += 1;
            }
            assert!(to - from < 5 * PIECE, "no place to cut {}", f.place());
            let start = if to == code.len() { "return " } else { ";" };
            write!(o, "\n{start}(function({varargs})\n").unwrap();
            self.block(f, from, to, o);
            write!(o, "end)({varargs})").unwrap();
            from = to;
        }
    }

    /// CLOSURE: register `a` becomes the function `c`.
    pub fn closure(&mut self, f: &Function, a: usize, c: &Proto, o: &mut String) {
        let id = self.id + 1; // the number `function` will give it
        let packed = c.upvalues.len() > MAX_UPVALUES;
        let target = f.reg(a);
        let mut before = String::new(); // statements that prepare the upvalues
        let mut items = vec![]; // of the table with all upvalues, when packed
        let mut upvals = vec![];
        // `local function f` captures its own register: Lua 5.4 stores the closure before it captures. Here the upvalue is set after.
        let mut own: Option<Upval> = None;
        for (j, u) in c.upvalues.iter().enumerate() {
            let (value, boxed, fresh) = if !u.in_stack {
                let up = &f.upvals[u.index];
                (up.name.clone(), up.boxed, false)
            } else {
                let reg = f.reg(u.index);
                match f.info.captures[&u.index] {
                    Capture::Native => (reg, false, false),
                    Capture::Value => (reg, false, true),
                    Capture::Box => {
                        write!(before, "if not b{0} then b{0}={{{reg}}} end ", u.index).unwrap();
                        (format!("b{}", u.index), true, true)
                    }
                }
            };
            let is_own = u.in_stack && u.index == a;
            if packed {
                let native = u.in_stack && f.info.captures[&u.index] == Capture::Native;
                assert!(!native, "native capture in a packed closure {}", f.place());
                let up = Upval { name: format!("u{id}[{}]", j + 1), boxed };
                items.push(if is_own { "false".into() } else { value });
                if is_own {
                    own = Some(up.clone());
                }
                upvals.push(up);
            } else if fresh {
                // a local of its own: the closure keeps this value when the register changes
                let up = Upval { name: format!("u{id}_{j}"), boxed };
                if is_own {
                    write!(before, "local {} ", up.name).unwrap();
                    if boxed {
                        write!(before, "{}=b{a} ", up.name).unwrap();
                    }
                    own = Some(up.clone());
                } else {
                    write!(before, "local {}={value} ", up.name).unwrap();
                }
                upvals.push(up);
            } else {
                upvals.push(Upval { name: value, boxed });
            }
        }
        if packed {
            write!(before, "local u{id}={{{}}} ", items.join(",")).unwrap();
        }
        let (first, after) = match own {
            None => (target, String::new()),
            Some(Upval { name, boxed: false }) if packed => (target.clone(), format!(" {name}={target}")),
            Some(Upval { name, boxed: false }) => (name.clone(), format!(" {target}={name}")),
            Some(Upval { name, boxed: true }) if packed => (target.clone(), format!(" b{a}[1]={target} {name}=b{a}")),
            Some(Upval { name, boxed: true }) => (target.clone(), format!(" {name}[1]={target}")),
        };
        write!(o, "do {before}{first}=").unwrap();
        self.function(c, upvals, &f.source, o);
        write!(o, "{after} end").unwrap();
    }
}

fn boxes(f: &Function) -> Vec<String> {
    f.info.captures.iter().filter(|c| *c.1 == Capture::Box).map(|c| format!("b{}", c.0)).collect()
}
