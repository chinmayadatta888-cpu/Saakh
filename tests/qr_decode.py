"""Reads a QR code back from the SVG on a card page, module by module, without a camera or extra packages."""

import re

from qrcode import base

ALPHANUMERIC = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ $%*+-./:"
ALIGNMENT = {1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30], 6: [6, 34], 7: [6, 22, 38], 8: [6, 24, 42],
             9: [6, 26, 46], 10: [6, 28, 50]}
MASKS = (lambda r, c: (r + c) % 2, lambda r, c: r % 2, lambda r, c: c % 3, lambda r, c: (r + c) % 3,
         lambda r, c: (r // 2 + c // 3) % 2, lambda r, c: r * c % 2 + r * c % 3,
         lambda r, c: (r * c % 2 + r * c % 3) % 2, lambda r, c: ((r + c) % 2 + r * c % 3) % 2)
LEVEL = {0b01: 1, 0b00: 0, 0b11: 3, 0b10: 2}  # The level as printed in the code -> the number qrcode uses for it.


def modules(svg):
    size = int(re.search(r'viewBox="0 0 (\d+) ', svg).group(1))
    grid = [[0] * size for _ in range(size)]
    for x, y, width in re.findall(r"M(\d+) (\d+)h(\d+)v1h-\d+z", re.search(r'class="qr-dark"[^>]* d="([^"]+)"', svg).group(1)):
        for column in range(int(x), int(x) + int(width)):
            grid[int(y)][column] = 1
    rows = [i for i, row in enumerate(grid) if any(row)]
    first, last = rows[0], rows[-1]
    return [row[first:last + 1] for row in grid[first:last + 1]], first


def decode(svg):
    grid, border = modules(svg)
    assert border == 4, "a QR code needs 4 empty modules around it"
    size = len(grid)
    version = (size - 17) // 4
    reserved = [[False] * size for _ in range(size)]

    def reserve(top, left, height, width):
        for r in range(max(0, top), min(size, top + height)):
            for c in range(max(0, left), min(size, left + width)):
                reserved[r][c] = True
    reserve(0, 0, 9, 9), reserve(0, size - 8, 9, 8), reserve(size - 8, 0, 8, 9), reserve(6, 0, 1, size), reserve(0, 6, size, 1)
    for r in ALIGNMENT[version]:
        for c in ALIGNMENT[version]:
            if (r, c) not in ((6, 6), (6, size - 7), (size - 7, 6)):
                reserve(r - 2, c - 2, 5, 5)
    if version >= 7:
        reserve(0, size - 11, 6, 3), reserve(size - 11, 0, 3, 6)
    form = int("".join(str(bit) for bit in grid[8][:5]), 2) ^ 0b10101
    level, mask = form >> 3, MASKS[form & 7]
    bits, upward, column = [], True, size - 1
    while column > 0:
        if column == 6:
            column -= 1
        for row in (range(size - 1, -1, -1) if upward else range(size)):
            for c in (column, column - 1):
                if not reserved[row][c]:
                    bits.append(grid[row][c] ^ (mask(row, c) == 0))
        upward, column = not upward, column - 2
    words = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits) - 7, 8)]
    lengths = [block.data_count for block in base.rs_blocks(version, LEVEL[level])]
    blocks, position = [[] for _ in lengths], 0
    for index in range(max(lengths)):
        for block, length in zip(blocks, lengths):
            if index < length:
                block.append(words[position])
                position += 1
    stream = "".join(f"{word:08b}" for block in blocks for word in block)
    at, text = 0, b""

    def take(count):
        nonlocal at
        at += count
        return int(stream[at - count:at] or "0", 2)
    while at + 4 <= len(stream) and (mode := take(4)):
        count = take({1: 10, 2: 9, 4: 8}[mode] if version < 10 else {1: 12, 2: 11, 4: 16}[mode])
        if mode == 4:
            text += bytes(take(8) for _ in range(count))
        elif mode == 2:
            for left in range(count, 0, -2):
                pair = take(11 if left > 1 else 6)
                text += (ALPHANUMERIC[pair // 45] + ALPHANUMERIC[pair % 45] if left > 1 else ALPHANUMERIC[pair]).encode()
        else:
            for left in range(count, 0, -3):
                digits = min(left, 3)
                text += f"{take({3: 10, 2: 7, 1: 4}[digits]):0{digits}d}".encode()
    return text.decode("utf-8")
