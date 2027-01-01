//! The instructions of a function as statements.
//!
//! A value that is used once, in the order in which it was made, is written where it is used, so that `r1=a.b r2=r1+1 c.d=r2` becomes
//! `c.d=a.b+1`. LuaJIT then needs fewer registers and less bytecode. Until its use, the value waits in `Body::held`; it is written
//! to its register (`flush`) as soon as anything could change it, or could notice that it is late.
use crate::analysis::{Capture, MAX_LOCALS};
use crate::gen::{Function, Gen};
use crate::op::{jump, reads, writes, Ins};
use crate::parse::{Const, Proto};
use crate::text::{constant, field, integer, name};
use std::collections::BTreeSet;
use std::fmt::Write;

/// The longest expression that waits for its use.
const MAX_EXPRESSION: usize = 4000;

/// What sort of expression a register waits for.
#[derive(Clone, PartialEq)]
enum Kind {
    /// A name or an index: needs parentheses nowhere.
    Prefix,
    /// A call; parentheses would cut its results to one.
    Call,
    Const,
    /// A concatenation: a string for certain.
    Text,
    Other,
    /// `object:name`, which waits for its call. The object goes to the next register.
    Method(String),
    /// A constructor that may still get its items (the number that Lua 5.4 makes room for), or its fields (those so far, and the size of
    /// the hash part).
    Array(usize),
    Fields(String, usize),
}

/// An expression that waits for its only use.
struct Held {
    reg: usize,
    text: String,
    kind: Kind,
    /// The registers it reads.
    deps: Vec<usize>,
}

impl Held {
    fn is_string(&self) -> bool {
        self.kind == Kind::Text || self.kind == Kind::Const && self.text.starts_with('"')
    }
    fn sets(&self, r: usize) -> bool {
        self.reg == r || matches!(self.kind, Kind::Method(_)) && self.reg + 1 == r
    }
}

/// What an instruction becomes.
enum Out {
    Statement(String),
    /// An assignment, and the jump that follows it in the same statement.
    Jump(String, String),
    /// A value for register A, which may wait.
    Value(Kind, String),
    /// All results of a call, or `...`: the next instruction that ends in an open list takes them.
    Open(String),
}

struct Body<'f> {
    f: &'f Function<'f>,
    held: Vec<Held>,
    /// Registers that hold a string for certain; `..` needs no conversion for them.
    strings: BTreeSet<usize>,
    /// An open list: its first register and the expression.
    open: Option<(usize, String)>,
}

impl Body<'_> {
    fn flush(&mut self, o: &mut String) {
        for h in self.held.drain(..) {
            let reg = self.f.reg(h.reg);
            if let Kind::Method(name) = &h.kind {
                let object = self.f.reg(h.reg + 1);
                writeln!(o, "{object}={} {reg}={object}.{name}", h.text).unwrap();
                self.strings.remove(&(h.reg + 1));
            } else {
                writeln!(o, "{reg}={}", h.text).unwrap();
            }
            if h.is_string() {
                self.strings.insert(h.reg);
            } else {
                self.strings.remove(&h.reg);
            }
        }
    }

    /// The registers whose values instruction `n` takes from `held`; `None` when it must read all of them from their registers. They
    /// must be the last ones, in the order in which the instruction evaluates them, and needed nowhere else.
    fn wanted(&self, n: usize, i: Ins) -> Option<Vec<usize>> {
        let (a, b, c) = (i.a(), i.b(), i.c());
        let (regs, by_expression) = reads(i, self.f.p.maxstack);
        let mut want: Vec<usize> = regs.into_iter().filter(|&r| self.held.iter().any(|h| h.sets(r))).collect();
        let stays = matches!(i.name(), "CLOSURE" | "CLOSE" | "TBC" | "JMP" | "LFALSESKIP" | "VARARGPREP");
        if !by_expression || !self.f.info.shared[n].is_empty() || stays {
            return None;
        }
        if want.is_empty() {
            return Some(want);
        }
        let is_method = |h: &&Held| matches!(h.kind, Kind::Method(_)) && want.contains(&h.reg);
        if let Some(h) = self.held.iter().find(is_method) {
            if !matches!(i.name(), "CALL" | "TAILCALL") || h.reg != a || b == 1 {
                return None;
            }
            want.retain(|&r| r != a + 1); // the object comes with the method
        }
        let last = &self.held[self.held.len().checked_sub(want.len())?..];
        if last.iter().zip(&want).any(|(h, &r)| h.reg != r) {
            return None;
        }
        let (from, to) = writes(i, self.f.p.maxstack);
        let needed = |r: usize| self.f.info.live_out[n].has(r) && !(from..to).contains(&r);
        let stores = matches!(i.name(), "SETFIELD" | "SETLIST" | "SETI");
        if i.name() != "TFORPREP" && want.iter().any(|&r| needed(r) && !(stores && r == a)) {
            return None;
        }
        if stores && want[0] == a {
            // a constructor grows by the store; any other table must be in its register
            let grows = match last[0].kind {
                Kind::Fields(..) => i.name() == "SETFIELD",
                Kind::Array(_) => {
                    let count = if b > 0 { b } else { self.open.as_ref().map_or(0, |open| open.0 - a - 1) };
                    i.name() == "SETLIST" && c == 0 && !i.k() && want.len() == count + 1
                }
                _ => false,
            };
            if !grows && (self.f.info.live_out[n].has(a) || i.name() == "SETLIST") {
                return None;
            }
        }
        Some(want)
    }
}

/// The operands of one instruction: expressions that waited for it, or registers.
struct Operands<'f> {
    f: &'f Function<'f>,
    taken: Vec<Held>,
}

impl Operands<'_> {
    fn write(&self, r: usize, parens: impl Fn(&Held) -> bool) -> String {
        match self.taken.iter().find(|h| h.reg == r) {
            None => self.f.reg(r),
            Some(h) if parens(h) => format!("({})", h.text),
            Some(h) => h.text.clone(),
        }
    }
    /// Where commas or brackets are around it.
    fn plain(&self, r: usize) -> String {
        self.write(r, |_| false)
    }
    /// Last in a list, where a call or `...` would give all its values.
    fn single(&self, r: usize) -> String {
        self.write(r, |h| {
            matches!(h.kind, Kind::Call | Kind::Other) && (h.text.ends_with(')') || h.text.contains("..."))
        })
    }
    /// Beside an operator.
    fn operand(&self, r: usize) -> String {
        self.write(r, |h| !matches!(h.kind, Kind::Prefix | Kind::Call | Kind::Const))
    }
    /// Before `.`, `[`, `:` or `(`.
    fn prefix(&self, r: usize) -> String {
        self.write(r, |h| !matches!(h.kind, Kind::Prefix | Kind::Call))
    }
    fn list(&self, from: usize, count: usize) -> String {
        let one = |r| if r + 1 == from + count { self.single(r) } else { self.plain(r) };
        (from..from + count).map(one).collect::<Vec<_>>().join(",")
    }
    /// Operand C of a store: a register or a constant.
    fn value(&self, i: Ins) -> String {
        if i.k() { constant(&self.f.p.consts[i.c()]) } else { self.single(i.c()) }
    }
}

/// Is this the game's random generator (`ed.rand`)? Its square of the seed is the only product that wraps at 64 bits.
fn is_generator(p: &Proto) -> bool {
    p.consts.contains(&Const::Str(b"random_seed".to_vec()))
}

/// An operation on two values. `pair` is the instruction after it, which names the metamethod.
fn arithmetic(f: &Function, i: Ins, pair: Ins, ops: &Operands) -> String {
    let op = i.name();
    let (b, c) = (i.b(), i.c());
    let base = op.trim_end_matches(['K', 'I']);
    let by_helper = matches!(base, "MOD" | "POW" | "IDIV" | "BAND" | "BOR" | "BXOR" | "SHL" | "SHR");
    let x = if by_helper { ops.plain(b) } else { ops.operand(b) };
    let y = if op.ends_with('I') {
        integer(i.sc())
    } else if op.ends_with('K') {
        constant(&f.p.consts[c])
    } else if by_helper {
        ops.single(c)
    } else {
        ops.operand(c)
    };
    // `2 + x` is compiled as `x + 2` with a flag for the metamethod
    let flipped = pair.k() && matches!(pair.name(), "MMBINI" | "MMBINK");
    let infix = |op: &str| if flipped { format!("{y}{op}{x}") } else { format!("{x}{op}{y}") };
    const TM_SUB: usize = 7;
    match base {
        // `x - 1` is compiled as ADDI with -1; the metamethod then is that of the subtraction
        "ADD" if op == "ADDI" && pair.name() == "MMBINI" && pair.c() == TM_SUB => format!("{x}-{}", integer(-i.sc())),
        "ADD" => infix("+"),
        "SUB" => format!("{x}-{y}"),
        "DIV" => format!("{x}/{y}"),
        "MUL" if op == "MUL" && b == c && is_generator(f.p) => format!("mulw({x},{y})"),
        "MUL" => infix("*"),
        // only here is the base in its register (`reads`); that of POW may be an expression, which must not be written twice
        "POW" if op == "POWK" && (y == "2" || y == "2.0") => format!("{0}*{0}", f.reg(b)),
        "SHL" if op == "SHLI" => format!("shl({y},{x})"), // sC << R[B]
        _ => format!("{}({x},{y})", base.to_lowercase()),
    }
}

/// The condition under which the JMP after a comparison is taken.
fn comparison(f: &Function, i: Ins, ops: &Operands) -> String {
    let x = ops.operand(i.a());
    let y = match i.name() {
        "EQ" | "LT" | "LE" => ops.operand(i.b()),
        "EQK" => constant(&f.p.consts[i.b()]),
        _ => integer(i.sb()),
    };
    let op = match &i.name()[..2] {
        "EQ" => return format!("{x}{}{y}", if i.k() { "==" } else { "~=" }),
        "LT" => "<",
        "LE" => "<=",
        "GT" => ">",
        _ => ">=",
    };
    // `not (x < y)` is no `x >= y`: with NaN both are false
    if i.k() { format!("{x}{op}{y}") } else { format!("not ({x}{op}{y})") }
}

impl Gen {
    /// Instructions [from, to) as statements. Loops call it for what is in them.
    pub fn block(&mut self, f: &Function, from: usize, to: usize, o: &mut String) {
        let mut body = Body { f, held: vec![], strings: BTreeSet::new(), open: None };
        let mut n = from;
        while n < to {
            if f.info.targets.contains(&n) {
                body.flush(o);
                writeln!(o, "::L{n}::").unwrap();
                body.strings.clear();
            }
            n = if f.info.live[n] { self.instruction(&mut body, n, to, o) } else { n + 1 };
        }
        body.flush(o);
    }

    /// Writes instruction `n`; gives the next one.
    fn instruction(&mut self, body: &mut Body, n: usize, to: usize, o: &mut String) -> usize {
        let f = body.f;
        let i = Ins(f.p.code[n]);
        let a = i.a();
        let want = body.wanted(n, i).unwrap_or_else(|| {
            body.flush(o);
            vec![]
        });
        let ops = Operands { f, taken: body.held.split_off(body.held.len() - want.len()) };
        // While a boxed register is shared, the box has its value: read it before each instruction, and write it back after.
        let shared = &f.info.shared[n];
        if !matches!(i.name(), "CLOSE" | "JMP") {
            for x in shared {
                write!(o, "if b{x} then {}=b{x}[1] end ", f.reg(*x)).unwrap();
            }
        }
        let (first, end) = writes(i, f.p.maxstack);
        let write_back = |o: &mut String| {
            for x in shared.iter().filter(|x| (first..end).contains(x)) {
                write!(o, " if b{x} then b{x}[1]={} end", f.reg(*x)).unwrap();
            }
        };
        let (out, next) = self.translate(body, n, to, &ops, o);
        let leave = if let Out::Jump(_, goto) = &out { goto.clone() } else { String::new() };
        match out {
            Out::Open(e) => {
                body.open = Some((a, e));
                if !shared.is_empty() {
                    o.push('\n');
                }
            }
            Out::Value(kind, text) => {
                let mut deps = reads(i, f.p.maxstack).0;
                deps.retain(|&r| !ops.taken.iter().any(|h| h.reg == r));
                deps.extend(ops.taken.iter().flat_map(|h| &h.deps));
                // inner functions may read or write these at any call
                let free = |r: usize| !matches!(f.info.captures.get(&r), Some(Capture::Native | Capture::Box));
                let is_method = matches!(kind, Kind::Method(_));
                let may_wait = shared.is_empty()
                    && free(a)
                    && (!is_method || free(a + 1))
                    && deps.iter().all(|&r| free(r))
                    && text.len() < MAX_EXPRESSION;
                let clash = |r: usize| body.held.iter().any(|h| h.sets(r) || h.deps.contains(&r));
                if !may_wait || clash(a) || is_method && clash(a + 1) {
                    body.flush(o);
                }
                body.held.push(Held { reg: a, text, kind, deps });
                if !may_wait {
                    body.flush(o);
                    let start = o.len();
                    write_back(o);
                    if o.len() > start {
                        o.push('\n');
                    }
                }
            }
            Out::Statement(s) | Out::Jump(s, _) => {
                body.flush(o);
                if s.starts_with('(') {
                    o.push(';'); // else it would call the line before
                }
                o.push_str(&s);
                if matches!(i.name(), "FORPREP" | "TFORPREP") {
                    body.strings.clear();
                } else {
                    body.strings.retain(|r| !(first..end).contains(r));
                }
                write_back(o);
                o.push_str(&leave); // after it: nothing behind a jump is run
                o.push('\n');
                assert!(body.open.is_none(), "an open list is not used at once {} pc {n}", f.place());
            }
        }
        if !matches!(i.name(), "FORPREP" | "TFORPREP") {
            for t in (n + 1..next.min(to)).filter(|t| f.info.targets.contains(t)) {
                panic!("a jump between an instruction and its argument {} pc {t}", f.place());
            }
        }
        next
    }

    /// Instruction `n` with its operands, and the number of the next one. Only loops and closures write to `o` themselves.
    fn translate(&mut self, body: &mut Body, n: usize, to: usize, ops: &Operands, o: &mut String) -> (Out, usize) {
        use Out::{Jump, Open, Statement, Value};
        let f = body.f;
        let (code, consts) = (&f.p.code, &f.p.consts);
        let i = Ins(code[n]);
        let (a, b, c) = (i.a(), i.b(), i.c());
        let target = f.reg(a);
        let pair = || Ins(code[n + 1]);
        let is_string = |r: usize| match ops.taken.iter().find(|h| h.reg == r) {
            Some(h) => h.is_string(),
            None => body.strings.contains(&r),
        };
        // `count` values, or all up to the end of the open list
        let open = body.open.clone();
        let list = |from: usize, count: Option<usize>| -> String {
            if let Some(count) = count {
                return ops.list(from, count);
            }
            let (start, e) = open.clone().unwrap_or_else(|| panic!("no open list {} pc {n}", f.place()));
            assert!(start >= from);
            (from..start).map(|r| ops.plain(r) + ",").collect::<String>() + &e
        };
        let go = |condition: String| Statement(format!("if {condition} then goto L{} end", jump(code, n + 1)));
        if matches!(i.name(), "CALL" | "TAILCALL" | "RETURN" | "SETLIST") && b == 0 {
            body.open = None; // taken by this instruction, through `list`
        }
        let out = match i.name() {
            "MOVE" if is_string(b) => Value(Kind::Text, ops.plain(b)),
            "MOVE" => Value(ops.taken.first().map_or(Kind::Prefix, |h| h.kind.clone()), ops.plain(b)),
            "LOADI" | "LOADF" => Value(Kind::Const, integer(i.sbx())),
            "LOADK" => Value(Kind::Const, constant(&consts[i.bx()])),
            "LOADKX" => return (Statement(format!("{target}={}", constant(&consts[pair().ax()]))), n + 2),
            "LOADFALSE" => Value(Kind::Const, "false".into()),
            "LOADTRUE" => Value(Kind::Const, "true".into()),
            "LFALSESKIP" => Jump(format!("{target}=false"), format!(" goto L{}", n + 2)),
            "LOADNIL" if b == 0 => Value(Kind::Const, "nil".into()),
            "LOADNIL" => Statement(format!("{}=nil", f.regs(a, b + 1))),
            "GETUPVAL" => Value(Kind::Prefix, f.upval(b)),
            "SETUPVAL" => Statement(format!("{}={}", f.upval(b), ops.plain(a))),
            "GETTABUP" => Value(Kind::Prefix, f.upval(b) + &field(&consts[c])),
            "GETTABLE" => Value(Kind::Prefix, format!("{}[{}]", ops.prefix(b), ops.plain(c))),
            "GETI" => Value(Kind::Prefix, format!("{}[{c}]", ops.prefix(b))),
            "GETFIELD" => Value(Kind::Prefix, ops.prefix(b) + &field(&consts[c])),
            "SETTABUP" => Statement(format!("{}{}={}", f.upval(a), field(&consts[b]), ops.value(i))),
            "SETTABLE" => Statement(format!("{}[{}]={}", ops.prefix(a), ops.plain(b), ops.value(i))),
            "SETI" => Statement(format!("{}[{b}]={}", ops.prefix(a), ops.value(i))),
            "SETFIELD" => match ops.taken.first() {
                Some(Held { reg, kind: Kind::Fields(fields, hash), .. }) if *reg == a => {
                    let key = name(&consts[b]).map_or_else(|| format!("[{}]", constant(&consts[b])), String::from);
                    let fields = format!("{fields}{key}={},", ops.value(i));
                    let text = format!("{{{fields}[nil]={hash}}}");
                    Value(Kind::Fields(fields, *hash), text)
                }
                _ => Statement(format!("{}{}={}", ops.prefix(a), field(&consts[b]), ops.value(i))),
            },
            "NEWTABLE" => {
                // the sizes decide the order of `pairs`, so they must be those of Lua 5.4
                let array = c + if i.k() { pair().ax() << 8 } else { 0 };
                let hash = if b > 0 { 1 << (b - 1) } else { 0 };
                let text = format!("tnew({array},{hash})");
                let out = match (array, hash) {
                    (0, 0) => Value(Kind::Array(0), "{}".into()),
                    (0, _) => Value(Kind::Fields(String::new(), hash), format!("{{[nil]={hash}}}")), // patch 0008
                    // LuaJIT's instruction for a table without constants has 11 bits for this size; their largest number stands for 2049
                    (..2046, 0) => Value(Kind::Array(array), text),
                    _ => Value(Kind::Call, text),
                };
                return (out, n + 2);
            }
            "SELF" => match consts.get(c).filter(|_| i.k()).and_then(name) {
                Some(method) if a + 1 < MAX_LOCALS => Value(Kind::Method(method.into()), ops.prefix(b)),
                _ => {
                    let key = if i.k() { field(&consts[c]) } else { format!("[{}]", f.reg(c)) };
                    let (object, this) = (ops.plain(b), f.reg(a + 1));
                    Statement(if !i.k() && c == a + 1 {
                        format!("{target},{this}={object}{key},{object}") // the key is where the object goes
                    } else {
                        format!("{this}={object} {target}={this}{key}")
                    })
                }
            },
            _ if i.is_arith() => return (Value(Kind::Other, arithmetic(f, i, pair(), ops)), n + 2),
            "MMBIN" | "MMBINI" | "MMBINK" | "VARARGPREP" | "EXTRAARG" => Statement(String::new()),
            "UNM" => Value(Kind::Other, format!("-({})", ops.plain(b))),
            "BNOT" => Value(Kind::Call, format!("bnot({})", ops.single(b))),
            "NOT" => Value(Kind::Other, format!("not {}", ops.operand(b))),
            "LEN" => Value(Kind::Other, format!("#{}", ops.operand(b))),
            "CONCAT" => {
                // `T` writes a number as Lua 5.4 does
                let one = |r| if is_string(r) { ops.operand(r) } else { format!("T({})", ops.single(r)) };
                Value(Kind::Text, (a..a + b).map(one).collect::<Vec<_>>().join(".."))
            }
            "CLOSE" => {
                Statement(f.info.shared[n].iter().filter(|&&x| x >= a).map(|x| format!("b{x}=nil ")).collect())
            }
            "TBC" => {
                let message = "luat: a to-be-closed variable is not supported"; // no battle uses one (census)
                Statement(format!("if {target} then ENV.error('{message}') end"))
            }
            "JMP" => Statement(format!("goto L{}", jump(code, n))),
            _ if i.is_compare() => return (go(comparison(f, i, ops)), n + 2),
            "TEST" => return (go(format!("{}{}", if i.k() { "" } else { "not " }, ops.operand(a))), n + 2),
            "TESTSET" => {
                let (value, not) = (f.reg(b), if i.k() { "" } else { "not " });
                let label = jump(code, n + 1);
                return (Jump(format!("if {not}{value} then {target}={value}"), format!(" goto L{label} end")), n + 2);
            }
            "CALL" | "TAILCALL" | "VARARG" => {
                let e = if i.name() == "VARARG" {
                    "...".to_string()
                } else if let Some((h, method)) = ops.taken.iter().find_map(|h| match &h.kind {
                    Kind::Method(method) => Some((h, method)),
                    _ => None,
                }) {
                    format!("{}:{method}({})", h.text, list(a + 2, b.checked_sub(2)))
                } else {
                    format!("{}({})", ops.prefix(a), list(a + 1, b.checked_sub(1)))
                };
                match (i.name(), c) {
                    ("TAILCALL", _) => Statement(format!("do return {e} end")),
                    (_, 0) => Open(e),
                    ("VARARG", 1) => Statement(String::new()),
                    (_, 1) => Statement(e),
                    ("VARARG", 2) => Value(Kind::Other, e),
                    (_, 2) => Value(Kind::Call, e),
                    _ => Statement(format!("{}={e}", f.regs(a, c - 1))),
                }
            }
            "RETURN" => Statement(format!("do return {} end", list(a, b.checked_sub(1)))),
            "RETURN0" => Statement("do return end".into()),
            "RETURN1" => Statement(format!("do return {} end", ops.single(a))),
            "FORPREP" => {
                let end = n + 1 + i.bx();
                assert_eq!(Ins(code[end]).name(), "FORLOOP");
                assert!(end < to, "a loop leaves its block {}", f.place());
                let (start, stop, mut step) = (ops.single(a), ops.single(a + 1), ops.single(a + 2));
                // LuaJIT's own loop with a step of zero never ends; a constant needs no test at run time
                if !step.trim_matches(['(', ')']).parse::<f64>().is_ok_and(|x| x != 0.0) {
                    step = format!("step({step})");
                }
                body.flush(o);
                writeln!(o, "for i={start},{stop},{step} do {}=i", f.reg(a + 3)).unwrap();
                self.block(f, n + 1, end, o);
                end_label(f, end, o);
                return (Statement("end".into()), end + 1);
            }
            "TFORPREP" => {
                let end = n + 1 + i.bx();
                let call = Ins(code[end]);
                assert_eq!(call.name(), "TFORCALL");
                assert!(end + 1 < to, "a loop leaves its block {}", f.place());
                let vars = (0..call.c()).map(|x| format!("v{x}")).collect::<Vec<_>>().join(",");
                let init = ops.list(a, 3);
                body.flush(o);
                writeln!(o, "do local next,s,c={init} for {vars} in next,s,c do {}={vars}", f.regs(a + 4, call.c())).unwrap();
                self.block(f, n + 1, end, o);
                end_label(f, end, o);
                return (Statement("end end".into()), end + 2);
            }
            "SETLIST" => {
                let (base, next) = if i.k() { (c + (pair().ax() << 8), n + 2) } else { (c, n + 1) };
                let out = if let Some(Held { kind: Kind::Array(array), .. }) = ops.taken.first().filter(|h| h.reg == a) {
                    // the table itself, not its first item, which may be a constructor, too;
                    // later groups of 50 items follow, but the room for them is made here (patch 0008)
                    let more = if b > 0 && *array > b { format!(",[nil]=-{array}") } else { String::new() };
                    Value(Kind::Other, format!("{{{}{more}}}", list(a + 1, (b > 0).then_some(b))))
                } else if b > 0 {
                    let one = |x| format!("{target}[{}]={}", base + x, ops.single(a + x));
                    Statement((1..=b).map(one).collect::<Vec<_>>().join(" "))
                } else {
                    Statement(format!("setlist({target},{base},{})", list(a + 1, None)))
                };
                return (out, next);
            }
            "CLOSURE" => {
                body.flush(o);
                self.closure(f, a, &f.p.protos[i.bx()], o);
                Statement(String::new())
            }
            other => panic!("{other}"),
        };
        (out, n + 1)
    }
}

/// The end of a loop's body, where a `goto continue` goes.
fn end_label(f: &Function, end: usize, o: &mut String) {
    if f.info.targets.contains(&end) {
        write!(o, "::L{end}::").unwrap();
    }
}
