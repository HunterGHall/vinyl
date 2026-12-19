"""A small QR code encoder (byte mode, error correction level M, versions 1 to 10), so the phone remote's code needs no
library. It follows the QR standard (ISO 18004): the text becomes data codewords, Reed-Solomon error correction is added
per block, the bits are laid out around the fixed patterns, and the best of the eight masks is chosen."""

ECC_PER_BLOCK = [0, 10, 16, 26, 18, 24, 16, 18, 22, 22, 26]  # level M, by version
BLOCKS = [0, 1, 1, 1, 2, 2, 4, 4, 4, 5, 5]
FORMAT_M = 0  # the two format bits that mean level M


def _raw_modules(ver: int) -> int:
    result = (16 * ver + 128) * ver + 64
    if ver >= 2:
        n = ver // 7 + 2
        result -= (25 * n - 10) * n - 55
        if ver >= 7:
            result -= 36
    return result


def _data_codewords(ver: int) -> int:
    return _raw_modules(ver) // 8 - ECC_PER_BLOCK[ver] * BLOCKS[ver]


def _mul(x: int, y: int) -> int:
    z = 0
    for i in range(7, -1, -1):
        z = (z << 1) ^ ((z >> 7) * 0x11D)
        z ^= ((y >> i) & 1) * x
    return z


def _divisor(degree: int) -> list:
    result = [0] * (degree - 1) + [1]
    root = 1
    for _ in range(degree):
        for j in range(degree):
            result[j] = _mul(result[j], root)
            if j + 1 < degree:
                result[j] ^= result[j + 1]
        root = _mul(root, 2)
    return result


def _remainder(data: list, divisor: list) -> list:
    result = [0] * len(divisor)
    for b in data:
        factor = b ^ result.pop(0)
        result.append(0)
        for i, coef in enumerate(divisor):
            result[i] ^= _mul(coef, factor)
    return result


def _codewords(text: bytes, ver: int) -> list:
    bits = [0, 1, 0, 0]  # byte mode
    count_bits = 8 if ver <= 9 else 16
    bits += [(len(text) >> i) & 1 for i in range(count_bits - 1, -1, -1)]
    for b in text:
        bits += [(b >> i) & 1 for i in range(7, -1, -1)]
    capacity = _data_codewords(ver) * 8
    bits += [0] * min(4, capacity - len(bits))
    bits += [0] * (-len(bits) % 8)
    data = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]
    pad = 0xEC
    while len(data) < capacity // 8:
        data.append(pad)
        pad ^= 0xEC ^ 0x11
    return data


def _interleave(data: list, ver: int) -> list:
    n_blocks, ecc_len = BLOCKS[ver], ECC_PER_BLOCK[ver]
    raw = _raw_modules(ver) // 8
    short_blocks = n_blocks - raw % n_blocks
    short_len = raw // n_blocks
    divisor = _divisor(ecc_len)
    blocks, k = [], 0
    for i in range(n_blocks):
        size = short_len - ecc_len + (0 if i < short_blocks else 1)
        dat = data[k:k + size]
        k += size
        ecc = _remainder(dat, divisor)
        if i < short_blocks:
            dat = dat + [0]
        blocks.append(dat + ecc)
    out = []
    for i in range(len(blocks[0])):
        for j, block in enumerate(blocks):
            if i != short_len - ecc_len or j >= short_blocks:
                out.append(block[i])
    return out


class _Grid:
    def __init__(self, ver: int):
        self.ver, self.size = ver, ver * 4 + 17
        self.m = [[False] * self.size for _ in range(self.size)]
        self.fn = [[False] * self.size for _ in range(self.size)]

    def put(self, x, y, dark):
        self.m[y][x] = bool(dark)
        self.fn[y][x] = True

    def patterns(self):
        for i in range(self.size):
            self.put(6, i, i % 2 == 0)
            self.put(i, 6, i % 2 == 0)
        for cx, cy in ((3, 3), (self.size - 4, 3), (3, self.size - 4)):
            for dy in range(-4, 5):
                for dx in range(-4, 5):
                    x, y = cx + dx, cy + dy
                    if 0 <= x < self.size and 0 <= y < self.size:
                        self.put(x, y, max(abs(dx), abs(dy)) not in (2, 4))
        pos = self.align_positions()
        n = len(pos)
        for i in range(n):
            for j in range(n):
                if not ((i == 0 and j == 0) or (i == 0 and j == n - 1) or (i == n - 1 and j == 0)):
                    for dy in range(-2, 3):
                        for dx in range(-2, 3):
                            self.put(pos[i] + dx, pos[j] + dy, max(abs(dx), abs(dy)) != 1)
        self.format_bits(0)
        self.version_bits()

    def align_positions(self):
        if self.ver == 1:
            return []
        n = self.ver // 7 + 2
        step = 26 if self.ver == 32 else (self.ver * 4 + n * 2 + 1) // (n * 2 - 2) * 2
        return list(reversed([self.size - 7 - i * step for i in range(n - 1)] + [6]))

    def format_bits(self, mask):
        data = FORMAT_M << 3 | mask
        rem = data
        for _ in range(10):
            rem = (rem << 1) ^ ((rem >> 9) * 0x537)
        bits = (data << 10 | rem) ^ 0x5412
        b = lambda i: (bits >> i) & 1
        for i in range(6):
            self.put(8, i, b(i))
        self.put(8, 7, b(6))
        self.put(8, 8, b(7))
        self.put(7, 8, b(8))
        for i in range(9, 15):
            self.put(14 - i, 8, b(i))
        for i in range(8):
            self.put(self.size - 1 - i, 8, b(i))
        for i in range(8, 15):
            self.put(8, self.size - 15 + i, b(i))
        self.put(8, self.size - 8, True)

    def version_bits(self):
        if self.ver < 7:
            return
        rem = self.ver
        for _ in range(12):
            rem = (rem << 1) ^ ((rem >> 11) * 0x1F25)
        bits = self.ver << 12 | rem
        for i in range(18):
            bit = (bits >> i) & 1
            a, b = self.size - 11 + i % 3, i // 3
            self.put(a, b, bit)
            self.put(b, a, bit)

    def place(self, data: list):
        i = 0
        right = self.size - 1
        while right >= 1:
            if right == 6:
                right = 5
            for vert in range(self.size):
                for j in range(2):
                    x = right - j
                    upward = ((right + 1) & 2) == 0
                    y = self.size - 1 - vert if upward else vert
                    if not self.fn[y][x] and i < len(data) * 8:
                        self.m[y][x] = bool((data[i >> 3] >> (7 - (i & 7))) & 1)
                        i += 1
            right -= 2

    def mask(self, k):
        for y in range(self.size):
            for x in range(self.size):
                flip = (
                    (x + y) % 2 == 0, y % 2 == 0, x % 3 == 0, (x + y) % 3 == 0, (x // 3 + y // 2) % 2 == 0,
                    x * y % 2 + x * y % 3 == 0, (x * y % 2 + x * y % 3) % 2 == 0, ((x + y) % 2 + x * y % 3) % 2 == 0,
                )[k]
                if flip and not self.fn[y][x]:
                    self.m[y][x] = not self.m[y][x]

    def penalty(self):
        n, m, score = self.size, self.m, 0
        for lines in (m, [list(col) for col in zip(*m)]):
            for row in lines:
                run = 1
                for i in range(1, n):
                    if row[i] == row[i - 1]:
                        run += 1
                    else:
                        score += run - 2 if run >= 5 else 0
                        run = 1
                score += run - 2 if run >= 5 else 0
                text = "".join("1" if v else "0" for v in row)
                score += 40 * (text.count("10111010000") + text.count("00001011101"))
        for y in range(n - 1):
            for x in range(n - 1):
                if m[y][x] == m[y][x + 1] == m[y + 1][x] == m[y + 1][x + 1]:
                    score += 3
        dark = sum(sum(r) for r in m)
        score += abs(dark * 20 - n * n * 10) // (n * n) * 10
        return score


def matrix(text: str) -> list:
    """The modules of a QR code for `text` (True is dark)."""
    raw = text.encode("utf-8")
    ver = next((v for v in range(1, 11) if _data_codewords(v) * 8 >= 4 + (8 if v <= 9 else 16) + len(raw) * 8), None)
    if ver is None:
        raise ValueError("That is too long for this QR encoder")
    codewords = _interleave(_codewords(raw, ver), ver)
    best = None
    for k in range(8):
        g = _Grid(ver)
        g.patterns()
        g.place(codewords)
        g.mask(k)
        g.format_bits(k)
        p = g.penalty()
        if best is None or p < best[0]:
            best = (p, g.m)
    return best[1]


def svg(text: str, border: int = 4, dark: str = "#000", light: str = "#fff") -> str:
    m = matrix(text)
    n = len(m) + border * 2
    cells = "".join(f"M{x + border} {y + border}h1v1h-1z" for y, row in enumerate(m) for x, v in enumerate(row) if v)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n} {n}" shape-rendering="crispEdges">'
            f'<rect width="{n}" height="{n}" fill="{light}"/><path d="{cells}" fill="{dark}"/></svg>')
