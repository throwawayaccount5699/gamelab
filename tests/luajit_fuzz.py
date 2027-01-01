"""Random programs about tables and bit operations, on Lua 5.4 and on LuaJIT (SIM-23). tests/test_luajit.py runs a few; many of them:

    .venv/bin/python -m tests.luajit_fuzz FIRST COUNT     # the seeds FIRST ... FIRST + COUNT - 1; exit 1 for a difference

The keys are integers, floats and booleans: their places are the same in every run of Lua 5.4. With strings and objects they are not
(that is what the tests of keys of all types are for). So a table with names as keys is only read, and one with a table as a key has
only that one."""
import random
import sys

# How a program runs on LuaJIT: options of jit.opt.start, or None for the interpreter alone. The loops of a program run 12 to 70 times.
MODES = {"interpreter": None, "jit": ("hotloop=9", "hotexit=3"), "jit, hot loops": ("hotloop=2", "hotexit=2", "maxside=100", "tryside=4")}

HEAD = """local OUT={} local sum=0
local function acc(v) if v==nil then sum=sum*3%65521 elseif type(v)=='string' then for j=1,#v do sum=(sum*31+v:byte(j))%65521 end elseif type(v)=='number' and v==v and v<1e9 and v>-1e9 then sum=math.tointeger((sum*7+math.floor(v))%65521) else sum=(sum+11)%65521 end end
local function va(m,...) if m==0 then return ... elseif m==1 then return 1 elseif m==2 then return 1,nil elseif m==3 then return nil,2,3 elseif m==4 then return 1,2,3,4 end return m,m,nil,m,m,m end
local function wrap(...) return {...} end
local function wrap2(...) return {7,...} end
local function count(...) local q={...} return #q end
local u={1,2,3,4,5,6,7} local n=3
local function text(v) return type(v)=='number' and string.format('%.14g',v) or type(v)=='table' and '{'..#v..'}' or type(v)=='function' and 'f' or tostring(v) end
local function dump(t) local o={} for k,v in pairs(t) do o[#o+1]=text(k)..'='..text(v) end return table.concat(o,' ') end"""


def program(seed):
    r = random.Random(seed)
    c = r.choice

    def key():
        k = r.randrange(14)
        if k < 5:
            return str(r.randrange(1, 10))
        return {5: lambda: str(c([0, -1, -3, 16, 17, 33, 100, 2**31, 2**31 - 1, -2**31, 2**40, 2**53])), 6: lambda: c(["true", "false"]),
                7: lambda: c(["0.5", "2.5", "-1.25", "1e300", "1/0", "-1/0"]), 8: lambda: "#t+1", 9: lambda: "#t",
                10: lambda: f"i%{r.randrange(2, 9)}", 11: lambda: f"i%{r.randrange(2, 9)}+1",
                12: lambda: f"(i%7)*{c(['0.5', '4', '-3', '1.5'])}", 13: lambda: c(["i", "-i", "i*2", "n"])}[k]()

    def value():
        return c(["1", "i", "nil", "nil", "n", "'s'", "i%3==0 and 1 or nil", "2.5", "false"])

    def item():
        k = r.randrange(6)
        return value() if k < 3 else f"[{c([str(r.randrange(1, 6)), '0.5', 'true', '-1', '17', 'n', 'i%5+1', 'i%4'])}]={value()}"

    def items(low, high):
        return [value() for _ in range(r.randrange(low, high))]

    def constructor():
        k = r.randrange(11)
        if k < 5:
            return "{" + ",".join(item() for _ in range(r.randrange(8))) + "}"
        return {5: lambda: "{" + ",".join([item() for _ in range(r.randrange(4))] + [c(["va(i%5)", "va(i%9,nil,3)", "table.unpack(u,1,i%6)"])]) + "}",
                6: lambda: "{" + ",".join(items(45, 120)) + "}", 7: lambda: "{va(i%8)}",
                8: lambda: "{" + ",".join([*items(48, 53), "va(i%7)"]) + "}",
                9: lambda: f"{c(['wrap', 'wrap2'])}({','.join(items(0, 9)) or 'va(i%8)'})",
                10: lambda: "{" + ",".join(["1"] * 50 + items(1, 60)) + "}"}[k]()

    def rich():
        """A constructor with fields, a list, more tables and calls, often in more than one group of 50 items."""
        one = [lambda: f"[{c(['0.5', 'true', '-1', '99', 'i%4+70'])}]={value()}", value, lambda: "{}", lambda: f"{{{value()}}}", lambda: "i", lambda: "(va(i%6))"]
        out = [c(one)() for _ in range(r.randrange(1, 6))] + ["i"] * c([0, 0, 47, 50, 97]) + [c(one)() for _ in range(r.randrange(3))]
        return "{" + ",".join(out + c([[], ["va(i%7)"], ["count(i,i)"]])) + "}"

    def assign():
        """`x` is a local that inner functions share."""
        a, b = f"({value()})", f"({value()})"
        return "x=" + c([f"{a} or {b}", f"{a} and {b}", f"x or {b}", f"x and {b}", f"{a} and x or {b}", f"i<{r.randrange(3, 30)}", f"not (i%5<{r.randrange(5)})", f"i%3=={r.randrange(3)}",
                         "not x", f"x=={a}", b, "va(i%7)", rich()])

    def shared():
        """Closures that change a local or a table, called or kept in a table, between uses by its own name."""
        k = r.randrange(1, 6)
        return c([lambda: f"local x,y={value()},i local f,g=function(v) x=v end,function() return x,y end f({value()}) {assign()} acc(x) acc((g())) f({value()}) {assign()} acc((g())) f(i) acc(x)",
                  lambda: f"local x={value()} local o={{set=function(v) x=v end,get=function() return x end}} o.set(i) {assign()} acc(o.get()) o.set({value()}) acc(x) t[{k}]=o.get()",
                  lambda: f"local q={c([constructor, rich])()} local f=function(k,v) q[k]=v return #q end acc(f({k},{value()})) acc(q[{k}]) f({key()},i) acc(#q) acc(q[{k}]) q[{k}]=n acc(f(9,nil)) acc(q[{k}]) acc(#q)",
                  lambda: f"local q={{0}} local f=function(v) q[1]=v end f(i) acc(q[1]) f({value()}) acc(q[1]) t[{k}]=q[1]",
                  lambda: f"local q={{n=0,m=i}} local f=function(v) q.n=v end f({value()}) acc(q.n) f(i) acc(q.n) q.n={value()} acc(q.n) acc(q.m)",
                  lambda: f"local f=function(k,v) t[k]=v end f({key()},{value()}) acc(#t) f({k},i) acc(t[{k}]) f=function() t={{{value()},i}} end f() acc(t[{c([1, 2])}])"])()

    def as_key():
        k = r.randrange(1, 4)
        return c([lambda: f"local q={{0,{value()}}} local set={{}} set[q]={c(['true', 'i', 'q'])} local w=next(set) w[{k}]=i acc(q[{k}]) acc(#q) w[{k}]={value()} acc(q[{k}])",
                  lambda: f"local q={{n=0}} local set={{}} set[q]=true for w in pairs(set) do w.n=i end acc(q.n) set[q]=nil acc(next(set))",
                  lambda: f"local q={rich()} local set={{[q]=i}} for w,v in pairs(set) do w[{k}]=v end acc(q[{k}]) acc(set[q]) acc(#q)"])()

    def bits():
        """Bit operations on integers around the borders: of 32 bits, of LuaJIT's `tobit` (2^51) and of the exact integers. All answers are below 2^53."""
        def number():
            power = c([31, 32, 51, 52, 53])
            low = c([str(r.randrange(1, 300)), f"i%{r.randrange(2, 99)}", "i", "n", "b"])
            return c(["", "-"]) + f"((1<<{power}){'-1-' if power == 53 else c(['+', '-'])}{low})"

        def small():
            return c([str(r.randrange(300)), "i", "-i", "n", "-1", "(1<<40)+i", number()])
        return (f"local b=i%50 local x,y={number()},{number()} for j=1,{r.randrange(1, 9)} do "
                + " ".join(c([lambda: f"acc(tostring({c(['x', 'y', number()])}{c('&|~')}{c(['x', 'y', small()])}))",
                              lambda: f"acc(tostring(x{c('&|~')}{small()}{c('&|~')}y))",
                              lambda: f"acc((x{c('&|~')}{small()})&{c([7, 8, 1023, 65535])})",
                              lambda: f"acc(tostring({c(['x', 'y', number()])}{c(['<<', '>>'])}{c(['j+10', 'i%50+11', r.randrange(11, 66)])}))",
                              lambda: f"acc(tostring(~{c(['x', 'y'])}))",
                              lambda: f"x=x{c('&|~')}{small()}",
                              lambda: "y=y//2+j"])() for _ in range(r.randrange(1, 7))) + " end")

    def op():
        k = r.randrange(44)
        if k >= 40:
            return f"do {bits()} end"
        if k >= 28:
            return "do " + (shared() if k < 34 else as_key() if k < 36 else f"local q={rich()} acc(#q) acc(q[{r.randrange(1, 5)}]) acc(q[0.5]) acc(dump(q))" if k < 38 else
                            f"local q={{x=i,{rich()[1:]} acc(q.x) acc(#q) acc(q[1]) acc(q[2])") + " end"
        if k < 9:
            return f"t[{key()}]={value()}"
        return {
            9: lambda: "table.insert(t,i)", 10: lambda: "if #t>0 then table.remove(t) end",
            11: lambda: f"if #t>0 then table.insert(t,1,{c(['i', '7'])}) end", 12: lambda: "if #t>1 then table.remove(t,1) end",
            13: lambda: "for k in pairs(t) do t[k]=nil end",
            14: lambda: f"for k,v in pairs(t) do if v=={c(['1', 'i', 'false'])} then t[k]=nil end end",
            15: lambda: f"for j=1,i%{r.randrange(2, 20)} do t[{c(['j', '#t+1', 'j*2', '20-j', '-j', 'j*0.5'])}]={c(['j', 'nil', 'i'])} end",
            16: lambda: "acc(#t)", 17: lambda: f"rawset(t,{key()},{value()})",
            18: lambda: f"table.move(t,1,{r.randrange(0, 7)},{r.randrange(1, 9)})", 19: lambda: f"acc(t[{key()}])",
            20: lambda: "for _,v in ipairs(t) do acc(v) end",
            21: lambda: c(["u=t t={} for j=1,3 do t[j]=u[j] end", "acc(select('#',table.unpack(t,1,5)))",
                           "local q=t t=setmetatable({},{__newindex=function(_,k,v) rawset(q,k,v) end,__index=q}) t[3]=i t[3]=nil acc(t[3]) t=q"]),
            22: lambda: (lambda k: f"t[{k}]={c(['nil', 'i'])} acc({c(['#t', 'rawlen(t)'])}) t[{k}]={value()}")(r.randrange(1, 9)),
            23: lambda: (lambda k: f"local q=t q[{k}]=nil acc(#t) t[{k}]=i acc(#q)")(r.randrange(1, 9)),
            24: lambda: "acc((next(t)))", 25: lambda: f"acc(count({','.join(items(0, 7))})) acc(count(table.unpack(t,1,i%7)))",
            26: lambda: "local q=table.pack(va(i%7)) acc(q.n) acc(#q) acc(select('#',table.unpack(q)))",
            27: lambda: "for k,v in next,t do acc(k) if v==i then t[k]=nil acc(#t) t[k]=1 end end"}[k]()
    out = [HEAD]
    for _ in range(14):
        body, each = " ".join(f"do {op()} end" if r.randrange(3) else op() for _ in range(r.randrange(1, 12))), f"local t={constructor()} "
        before = ""
        if r.randrange(4) == 0:
            before, each = "local t={} ", ""
        out.append(f"do {before}for i=1,{c([12, 30, 70])} do {each}{body} if i%{c([1, 7, 10])}==0 then OUT[#OUT+1]=#t..'|'..sum..'|'..dump(t) end end end")
    return "\n".join([*out, "return table.concat(OUT,'\\n')"])


def run(lua, code):
    try:
        return str(lua.execute(code)).split("\n")
    except Exception as e:  # both engines must refuse the same programs, but their texts differ
        return ["error " + type(e).__name__]


def differences(engine, seed):
    """[(mode, number of the first line that differs, Lua 5.4's, LuaJIT's)] for one program."""
    from lupa import lua54
    code = program(seed)
    want, found = run(lua54.LuaRuntime(), code), []
    for mode, options in MODES.items():
        lua = engine()
        lua.engine.jit.opt.start(*options) if options else lua.engine.jit.off()
        got = run(lua, code)
        if got != want:
            found.append((mode, *next(((n, w, g) for n, (w, g) in enumerate(zip(want, got)) if w != g), (len(want), "", ""))))
    return found, want


def main(first, count):
    from gamelab import luajit
    bad = lines = errors = 0
    for seed in range(first, first + count):
        found, want = differences(luajit.runtime_class(), seed)
        lines, errors, bad = lines + len(want), errors + want[0].startswith("error"), bad + bool(found)
        for f in found:
            print(seed, *f, sep=" | ", flush=True)
    print(f"{count} programs from seed {first}, {lines} lines, {errors} that Lua 5.4 refuses, {len(MODES)} modes: {bad} programs differ")
    return int(bad > 0)


if __name__ == "__main__":
    sys.exit(main(int(sys.argv[1]), int(sys.argv[2])))
