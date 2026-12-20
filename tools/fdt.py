"""Read flattened device trees and validate boot images."""

import hashlib
from pathlib import Path
import struct


def read_fdt(data):
    if len(data) < 40:
        raise ValueError("truncated FDT header")
    magic, total, structs, strings, reserve, version, last, cpu, string_size, struct_size = struct.unpack(">10I", data[:40])
    if magic != 0xd00dfeed or total != len(data):
        raise ValueError("incomplete or concatenated FDT")
    if version != 17 or last > 17:
        raise ValueError("unsupported FDT version")
    if structs % 4 or reserve % 8 or min(structs, strings, reserve) < 40:
        raise ValueError("unaligned or overlapping FDT header")
    if structs + struct_size > total or strings + string_size > total or struct_size < 4:
        raise ValueError("FDT block outside file")
    if max(structs, strings) < min(structs + struct_size, strings + string_size):
        raise ValueError("overlapping FDT structure and strings")
    reservations = []
    pos = reserve
    while pos + 16 <= min(structs, strings):
        address, size = struct.unpack_from(">QQ", data, pos)
        pos += 16
        if address == size == 0:
            break
        reservations.append((address, size))
    else:
        raise ValueError("unterminated FDT reserve map")
    tree, stack, handles = {}, [], {}
    pos, end = structs, structs + struct_size
    while pos + 4 <= end:
        token = struct.unpack_from(">I", data, pos)[0]
        pos += 4
        if token == 1:
            stop = data.find(b"\0", pos, end)
            if stop < 0:
                raise ValueError("unterminated FDT node name")
            name = data[pos:stop].decode()
            if "/" in name or (not stack and (name or tree)):
                raise ValueError("invalid FDT root/node name")
            path = (stack[-1].rstrip("/") + "/" + name) if stack else "/"
            if path in tree:
                raise ValueError("duplicate FDT node: " + path)
            tree[path] = {}
            stack.append(path)
            pos = (stop + 4) & ~3
        elif token == 2:
            if not stack:
                raise ValueError("unbalanced FDT nodes")
            stack.pop()
        elif token == 3:
            if not stack or pos + 8 > end:
                raise ValueError("invalid FDT property")
            size, nameoff = struct.unpack_from(">II", data, pos)
            pos += 8
            if nameoff >= string_size or pos + size > end:
                raise ValueError("FDT property outside block")
            stop = data.find(b"\0", strings + nameoff, strings + string_size)
            if stop < 0:
                raise ValueError("unterminated FDT property name")
            name = data[strings + nameoff:stop].decode()
            if name in tree[stack[-1]]:
                raise ValueError("duplicate FDT property")
            tree[stack[-1]][name] = data[pos:pos + size]
            pos = (pos + size + 3) & ~3
        elif token == 4:
            continue
        elif token == 9:
            if not tree or stack or any(data[pos:end]):
                raise ValueError("unbalanced FDT end")
            break
        else:
            raise ValueError("unknown FDT structure token")
    else:
        raise ValueError("missing FDT end token")
    for path, props in tree.items():
        candidates = [props[key] for key in ("phandle", "linux,phandle") if key in props]
        if candidates:
            if any(len(value) != 4 for value in candidates) or len(set(candidates)) != 1:
                raise ValueError("invalid/mismatched phandle")
            value = int.from_bytes(candidates[0], "big")
            if value in (0, 0xffffffff) or value in handles:
                raise ValueError("invalid/duplicate phandle")
            handles[value] = path
    return {"tree": tree, "phandles": handles, "reservations": reservations, "boot_cpu": cpu}


def fdt_info(path):
    data = Path(path).read_bytes()
    if not 40 <= len(data) <= 0x200000:
        raise ValueError(f"{path}: DTB exceeds ARM64 size limits")
    tree = read_fdt(data)["tree"]

    def strings(node, key):
        value = tree.get(node, {}).get(key, b"")
        if value and not value.endswith(b"\0"):
            raise ValueError(f"{path}: invalid FDT string {node}/{key}")
        return [item.decode() for item in value.split(b"\0") if item]

    return {
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "complete_fdt": True,
        "model": strings("/", "model"),
        "compatible": strings("/", "compatible"),
        "chosen_bootargs": strings("/chosen", "bootargs"),
        "board_topology_verified": False,
    }
