//! The instructions of Lua 5.4: their fields, what follows them, and the registers they read and write.

const NAMES: [&str; 83] = [
    "MOVE", "LOADI", "LOADF", "LOADK", "LOADKX", "LOADFALSE", "LFALSESKIP", "LOADTRUE", "LOADNIL",
    "GETUPVAL", "SETUPVAL", "GETTABUP", "GETTABLE", "GETI", "GETFIELD", "SETTABUP", "SETTABLE", "SETI", "SETFIELD",
    "NEWTABLE", "SELF",
    "ADDI", "ADDK", "SUBK", "MULK", "MODK", "POWK", "DIVK", "IDIVK", "BANDK", "BORK", "BXORK", "SHRI", "SHLI",
    "ADD", "SUB", "MUL", "MOD", "POW", "DIV", "IDIV", "BAND", "BOR", "BXOR", "SHL", "SHR",
    "MMBIN", "MMBINI", "MMBINK", "UNM", "BNOT", "NOT", "LEN", "CONCAT", "CLOSE", "TBC", "JMP",
    "EQ", "LT", "LE", "EQK", "EQI", "LTI", "LEI", "GTI", "GEI", "TEST", "TESTSET",
    "CALL", "TAILCALL", "RETURN", "RETURN0", "RETURN1",
    "FORLOOP", "FORPREP", "TFORPREP", "TFORCALL", "TFORLOOP", "SETLIST", "CLOSURE",
    "VARARG", "VARARGPREP", "EXTRAARG",
];

/// An instruction, with the field names of lopcodes.h.
#[derive(Clone, Copy)]
pub struct Ins(pub u32);

impl Ins {
    pub fn name(self) -> &'static str {
        NAMES[(self.0 & 127) as usize]
    }
    pub fn a(self) -> usize {
        (self.0 >> 7 & 255) as usize
    }
    pub fn b(self) -> usize {
        (self.0 >> 16 & 255) as usize
    }
    pub fn c(self) -> usize {
        (self.0 >> 24) as usize
    }
    pub fn k(self) -> bool {
        self.0 >> 15 & 1 == 1
    }
    pub fn bx(self) -> usize {
        (self.0 >> 15) as usize
    }
    pub fn ax(self) -> usize {
        (self.0 >> 7) as usize
    }
    /// The signed fields are stored with an offset.
    pub fn sbx(self) -> i64 {
        self.bx() as i64 - 65_535
    }
    pub fn sj(self) -> i64 {
        self.ax() as i64 - 16_777_215
    }
    pub fn sb(self) -> i64 {
        self.b() as i64 - 127
    }
    pub fn sc(self) -> i64 {
        self.c() as i64 - 127
    }

    /// An operation on two values; an MMBIN instruction for its metamethod always follows.
    pub fn is_arith(self) -> bool {
        matches!(
            self.name(),
            "ADDI" | "ADDK" | "SUBK" | "MULK" | "MODK" | "POWK" | "DIVK" | "IDIVK" | "BANDK" | "BORK" | "BXORK"
                | "SHRI" | "SHLI" | "ADD" | "SUB" | "MUL" | "MOD" | "POW" | "DIV" | "IDIV" | "BAND" | "BOR" | "BXOR"
                | "SHL" | "SHR"
        )
    }

    pub fn is_compare(self) -> bool {
        matches!(self.name(), "EQ" | "LT" | "LE" | "EQK" | "EQI" | "LTI" | "LEI" | "GTI" | "GEI")
    }

    /// A condition; the JMP after it is taken when it holds, and skipped when not.
    pub fn is_test(self) -> bool {
        self.is_compare() || matches!(self.name(), "TEST" | "TESTSET")
    }
}

/// Where the JMP at `n` goes.
pub fn jump(code: &[u32], n: usize) -> usize {
    let i = Ins(code[n]);
    assert_eq!(i.name(), "JMP");
    (n as i64 + 1 + i.sj()) as usize
}

/// The instructions that can run after the one at `n`. An instruction and its argument (EXTRAARG, MMBIN, the JMP of a test) count
/// as one, and a jump comes last.
pub fn successors(code: &[u32], n: usize) -> Vec<usize> {
    let i = Ins(code[n]);
    match i.name() {
        "RETURN" | "RETURN0" | "RETURN1" | "TAILCALL" => vec![],
        "JMP" => vec![jump(code, n)],
        "FORLOOP" | "TFORLOOP" => vec![n + 1 - i.bx(), n + 1],
        "FORPREP" => vec![n + 1, n + 2 + i.bx()],
        "TFORPREP" => vec![n + 1 + i.bx()],
        "LFALSESKIP" | "LOADKX" | "NEWTABLE" => vec![n + 2],
        "SETLIST" if i.k() => vec![n + 2],
        _ if i.is_arith() => vec![n + 2],
        _ if i.is_test() => vec![n + 2, jump(code, n + 1)],
        _ => vec![n + 1],
    }
}

/// The registers an instruction writes: [from, to).
pub fn writes(i: Ins, maxstack: usize) -> (usize, usize) {
    let a = i.a();
    match i.name() {
        "SETUPVAL" | "SETTABUP" | "SETTABLE" | "SETI" | "SETFIELD" | "SETLIST" | "MMBIN" | "MMBINI" | "MMBINK"
        | "EXTRAARG" | "CLOSE" | "TBC" | "JMP" | "TEST" | "TAILCALL" | "RETURN" | "RETURN0" | "RETURN1"
        | "VARARGPREP" | "TFORPREP" | "TFORLOOP" => (0, 0),
        _ if i.is_compare() => (0, 0),
        "LOADNIL" => (a, a + i.b() + 1),
        "SELF" => (a, a + 2),
        "CALL" | "VARARG" if i.c() == 0 => (a, maxstack), // all results
        "CALL" | "VARARG" => (a, a + i.c() - 1),
        "FORPREP" | "FORLOOP" => (a, a + 4),
        "TFORCALL" => (a + 4, a + 4 + i.c()),
        _ => (a, a + 1),
    }
}

/// The registers an instruction reads, in the order in which its Lua expression evaluates them. `true`: each may be replaced by the
/// expression that made its value (not so when the text names a register twice).
pub fn reads(i: Ins, maxstack: usize) -> (Vec<usize>, bool) {
    let (a, b, c) = (i.a(), i.b(), i.c());
    let with_value = |mut regs: Vec<usize>| {
        if !i.k() {
            regs.push(c); // else a constant
        }
        regs
    };
    // `count` is one more than the number; 0 is "up to the last result of the call before"
    let list = |from: usize, count: usize| -> Vec<usize> {
        if count == 0 { (from..maxstack).collect() } else { (from..from + count - 1).collect() }
    };
    match i.name() {
        "MOVE" | "GETI" | "GETFIELD" | "UNM" | "BNOT" | "NOT" | "LEN" | "ADDI" | "SHRI" | "SHLI" | "ADDK" | "SUBK"
        | "MULK" | "MODK" | "DIVK" | "IDIVK" | "BANDK" | "BORK" | "BXORK" => (vec![b], true),
        "POWK" => (vec![b], false), // x^2 is written x*x
        "GETTABLE" | "ADD" | "SUB" | "MUL" | "MOD" | "POW" | "DIV" | "IDIV" | "BAND" | "BOR" | "BXOR" | "SHL" | "SHR" => {
            (vec![b, c], b != c)
        }
        "SETTABUP" => (with_value(vec![]), true),
        "SETTABLE" => (with_value(vec![a, b]), true),
        "SETI" | "SETFIELD" => (with_value(vec![a]), true),
        "SETUPVAL" | "RETURN1" | "TEST" | "EQK" | "EQI" | "LTI" | "LEI" | "GTI" | "GEI" => (vec![a], true),
        "EQ" | "LT" | "LE" => (vec![a, b], a != b),
        "SELF" => (with_value(vec![b]), i.k()),
        "TESTSET" => (vec![b], false),
        "CONCAT" => ((a..a + b).collect(), true),
        "CALL" | "TAILCALL" => (list(a, if b == 0 { 0 } else { b + 1 }), true),
        "RETURN" => (list(a, b), true),
        "SETLIST" => (list(a, if b == 0 { 0 } else { b + 2 }), true),
        "FORPREP" | "TFORPREP" => ((a..a + 3).collect(), true),
        "FORLOOP" | "TFORCALL" => ((a..a + 3).collect(), false),
        "TBC" => (vec![a], false),
        _ => (vec![], true),
    }
}

/// A set of registers (at most 255).
#[derive(Clone, Copy, Default, PartialEq)]
pub struct Regs([u64; 4]);

impl Regs {
    pub fn has(&self, r: usize) -> bool {
        self.0[r >> 6] >> (r & 63) & 1 == 1
    }
    pub fn insert(&mut self, r: usize) {
        self.0[r >> 6] |= 1 << (r & 63);
    }
    pub fn remove(&mut self, r: usize) {
        self.0[r >> 6] &= !(1 << (r & 63));
    }
    pub fn extend(&mut self, other: &Regs) {
        for (x, y) in self.0.iter_mut().zip(other.0) {
            *x |= y;
        }
    }
}
