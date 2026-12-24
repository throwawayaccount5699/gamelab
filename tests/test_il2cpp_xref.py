import unittest

from tools.il2cpp_xref import xrefs

# Hand-written llvm-objdump lines in the arm64 shape IL2CPP emits for a string-literal load.
ASM = """\
 1000:      	adrp	x8, 0x8b87000 <dyld_stub_binder+0x8b87000>
 1004:      	ldr	x1, [x8, #0xad0]
 2000:      	adrp	x9, 0x8b87000 <dyld_stub_binder+0x8b87000>
 2004:      	add	x0, x9, #0xa30
 2008:      	ldr	x1, [x9, #0xff8]
 3000:      	ldr	x1, [x10, #0xad0]
""".splitlines()


class XrefTests(unittest.TestCase):
    def test_adrp_pairs_map_to_containing_method(self):
        slots = {0x8B87AD0: "battle", 0x8B87A30: "field", 0x8B87FF8: "other"}
        methods = [(0x2000, "B$$cctor"), (0x1000, "A$$Execute"), (0x3000, "C$$NoPage")]
        hits = xrefs(ASM, slots, methods)
        self.assertEqual(hits, {"battle": {"A$$Execute"}, "field": {"B$$cctor"}, "other": {"B$$cctor"}})


if __name__ == "__main__":
    unittest.main()
