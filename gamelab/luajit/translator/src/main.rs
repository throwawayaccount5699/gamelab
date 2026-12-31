//! luat: Lua 5.4 bytecode to LuaJIT 2.1 source.
//!
//!     luat < IN > OUT           translate; OUT is a chunk that is called with the environment and the helpers
//!     luat helpers              the names of those helpers, in order (rt.lua has them)
//!     luat dis IN LINE          the instructions of the functions that start at LINE
//!     luat scan IN...           a census: integers that are not exact as doubles, and the metamethod names in use
//!
//! Why source and not LuaJIT bytecode: LuaJIT's own parser then allocates its registers, and its errors stay readable.
//!
//! How: one Lua function per function, registers as locals, jumps as goto, `for` loops kept as loops (LuaJIT compiles those best).
//!
//! Not kept, because integers are doubles here (exact up to 2^53): which whole numbers were floats (`1.0` prints as `1`), and
//! products that wrap at 64 bits, except the game's random generator. A to-be-closed variable raises an error when it is reached.
//! LuaJIT must have the patches of `../patches` and LUAJIT_ENABLE_LUA52COMPAT (`#` and pairs with metamethods).
mod analysis;
mod body;
mod gen;
mod op;
mod parse;
mod text;

use op::Ins;
use parse::{chunk, Const, Proto};
use std::collections::{BTreeMap, BTreeSet};
use std::io::{Read, Write};

/// Calls `f` on a function and all inside it, with the name of its source.
fn walk<'a>(p: &'a Proto, source: &str, f: &mut impl FnMut(&'a Proto, &str)) {
    let source = p.source.as_deref().unwrap_or(source).to_string();
    f(p, &source);
    for c in &p.protos {
        walk(c, &source, f);
    }
}

fn disassemble(p: &Proto, source: &str) {
    let ups: Vec<_> = p.upvalues.iter().map(|u| (u.in_stack, u.index)).collect();
    println!("{source}:{} params {} stack {} upvalues {ups:?}", p.line, p.nparams, p.maxstack);
    for (n, &word) in p.code.iter().enumerate() {
        let i = Ins(word);
        let name = i.name();
        let mut line = format!("{n:4} {name:10} A{} B{} C{} k{} Bx{}", i.a(), i.b(), i.c(), i.k() as u8, i.bx());
        let mut show = |field: &str, k: usize| {
            if let Some(k) = p.consts.get(k) {
                line += &format!("  {field}={}", text::constant(k));
            }
        };
        match name {
            "LOADK" => show("Bx", i.bx()),
            "GETFIELD" | "GETTABUP" | "SELF" => show("C", i.c()),
            "SETFIELD" | "SETTABUP" | "EQK" => show("B", i.b()),
            _ if i.is_arith() && name.ends_with('K') => show("C", i.c()),
            _ => {}
        }
        if i.k() && name.starts_with("SET") {
            show("C", i.c());
        }
        println!("{line}");
    }
}

fn scan(chunks: &[Proto]) {
    let mut big: BTreeMap<u64, BTreeSet<i64>> = BTreeMap::new(); // the integers that share a double
    let mut meta: BTreeMap<String, usize> = BTreeMap::new();
    let mut count = 0;
    for p in chunks {
        walk(p, "?", &mut |p, _| {
            for k in &p.consts {
                match k {
                    Const::Int(i) if i.unsigned_abs() > 1 << 53 => {
                        count += 1;
                        big.entry((*i as f64).to_bits()).or_default().insert(*i);
                    }
                    Const::Str(s) if s.starts_with(b"__") && s.len() < 14 => {
                        *meta.entry(String::from_utf8_lossy(s).into_owned()).or_default() += 1;
                    }
                    _ => {}
                }
            }
        });
    }
    let shared = big.values().filter(|s| s.len() > 1).count();
    println!("{count} integer constants above 2^53, {} doubles, {shared} of them shared by several integers", big.len());
    println!("{}", meta.iter().map(|(k, n)| format!("{k} {n}")).collect::<Vec<_>>().join(", "));
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let read = |file: &str| chunk(&std::fs::read(file).unwrap_or_else(|e| panic!("{file}: {e}")));
    match args.first().map(String::as_str) {
        None => {
            let mut input = vec![];
            std::io::stdin().read_to_end(&mut input).unwrap();
            std::io::stdout().write_all(gen::translate(&chunk(&input)).as_bytes()).unwrap();
        }
        Some("helpers") => println!("{}", gen::HELPERS),
        Some("dis") => {
            let line: usize = args[2].parse().unwrap();
            walk(&read(&args[1]), "?", &mut |p, source| {
                if p.line == line {
                    disassemble(p, source);
                }
            });
        }
        Some("scan") => scan(&args[1..].iter().map(|f| read(f)).collect::<Vec<_>>()),
        Some(other) => panic!("unknown command {other}"),
    }
}
