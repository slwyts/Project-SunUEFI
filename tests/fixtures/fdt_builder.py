"""Build small FDT test inputs and modify copies of factory captures."""

import struct


def write_fdt(parsed):
    tree = parsed["tree"]
    names, strings, body = {}, bytearray(), bytearray()
    children = {path: [] for path in tree}
    for path in tree:
        if path != "/":
            parent = path.rsplit("/", 1)[0] or "/"
            if parent not in tree:
                raise ValueError("missing FDT parent")
            children[parent].append(path)

    def emit(path):
        body.extend(struct.pack(">I", 1))
        body.extend((path.rsplit("/", 1)[-1] if path != "/" else "").encode() + b"\0")
        body.extend(b"\0" * (-len(body) % 4))
        for name, data in tree[path].items():
            if name not in names:
                names[name] = len(strings)
                strings.extend(name.encode() + b"\0")
            body.extend(struct.pack(">III", 3, len(data), names[name]))
            body.extend(data)
            body.extend(b"\0" * (-len(body) % 4))
        for child in children[path]:
            emit(child)
        body.extend(struct.pack(">I", 2))

    emit("/")
    body.extend(struct.pack(">I", 9))
    reserve = b"".join(struct.pack(">QQ", *row) for row in parsed["reservations"]) + bytes(16)
    structure_offset = 40 + len(reserve)
    string_offset = structure_offset + len(body)
    header = struct.pack(">10I", 0xd00dfeed, string_offset + len(strings), structure_offset,
                         string_offset, 40, 17, 16, parsed["boot_cpu"], len(strings), len(body))
    return header + reserve + body + strings
