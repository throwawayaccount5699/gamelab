//! Reader for Lua 5.4 binary chunks (string.dump, luac).

/// A constant of a function.
#[derive(Clone, Debug, PartialEq)]
pub enum Const {
    Nil,
    Bool(bool),
    Int(i64),
    Num(f64),
    Str(Vec<u8>),
}

/// Where a closure takes an upvalue from: a register of the enclosing function, or one of its upvalues.
pub struct Upvalue {
    pub in_stack: bool,
    pub index: usize,
}

/// One function.
pub struct Proto {
    pub source: Option<String>,
    pub line: usize,
    pub nparams: usize,
    pub vararg: bool,
    pub maxstack: usize,
    pub code: Vec<u32>,
    pub consts: Vec<Const>,
    pub upvalues: Vec<Upvalue>,
    pub protos: Vec<Proto>,
}

struct Reader<'a> {
    data: &'a [u8],
    pos: usize,
}

impl Reader<'_> {
    fn take(&mut self, n: usize) -> &[u8] {
        let s = &self.data[self.pos..self.pos + n];
        self.pos += n;
        s
    }

    fn byte(&mut self) -> u8 {
        self.take(1)[0]
    }

    /// 7 bits a byte, the highest first; the last byte has bit 7 set.
    fn size(&mut self) -> usize {
        let mut x = 0;
        loop {
            let b = self.byte();
            x = x << 7 | (b & 127) as usize;
            if b & 128 != 0 {
                return x;
            }
        }
    }

    fn u64(&mut self) -> u64 {
        u64::from_le_bytes(self.take(8).try_into().unwrap())
    }

    /// The size is written plus one; 0 is no string.
    fn string(&mut self) -> Option<Vec<u8>> {
        let n = self.size();
        (n > 0).then(|| self.take(n - 1).to_vec())
    }

    fn constant(&mut self) -> Const {
        match self.byte() {
            0 => Const::Nil,
            1 => Const::Bool(false),
            17 => Const::Bool(true),
            3 => Const::Int(self.u64() as i64),
            19 => Const::Num(f64::from_bits(self.u64())),
            4 | 20 => Const::Str(self.string().expect("null string constant")),
            tag => panic!("constant tag {tag}"),
        }
    }

    fn upvalue(&mut self) -> Upvalue {
        let u = Upvalue { in_stack: self.byte() != 0, index: self.byte() as usize };
        self.byte(); // its kind
        u
    }

    fn proto(&mut self) -> Proto {
        let source = self.string().map(|s| String::from_utf8_lossy(&s).into_owned());
        let line = self.size();
        self.size(); // its last line
        let nparams = self.byte() as usize;
        let vararg = self.byte() != 0;
        let maxstack = self.byte() as usize;
        let n = self.size();
        let code = self.take(4 * n).chunks(4).map(|c| u32::from_le_bytes(c.try_into().unwrap())).collect();
        let consts = (0..self.size()).map(|_| self.constant()).collect();
        let upvalues = (0..self.size()).map(|_| self.upvalue()).collect();
        let protos = (0..self.size()).map(|_| self.proto()).collect();
        self.skip_debug();
        Proto { source, line, nparams, vararg, maxstack, code, consts, upvalues, protos }
    }

    fn skip_debug(&mut self) {
        let n = self.size(); // a line step per instruction
        self.take(n);
        for _ in 0..self.size() {
            self.size(); // absolute lines: instruction, line
            self.size();
        }
        for _ in 0..self.size() {
            self.string(); // local variables: name, first and last instruction
            self.size();
            self.size();
        }
        for _ in 0..self.size() {
            self.string(); // names of the upvalues
        }
    }
}

/// The main function of a chunk.
pub fn chunk(data: &[u8]) -> Proto {
    // signature, version, format, check bytes, then the sizes of an instruction, an integer and a float
    let header = b"\x1bLua\x54\0\x19\x93\r\n\x1a\n\x04\x08\x08";
    assert!(data.len() > 32 && data.starts_with(header), "not a Lua 5.4 binary chunk");
    let mut r = Reader { data, pos: 32 }; // 31 bytes of header, then the number of upvalues of the main function
    let p = r.proto();
    assert_eq!(r.pos, data.len(), "trailing bytes");
    p
}
