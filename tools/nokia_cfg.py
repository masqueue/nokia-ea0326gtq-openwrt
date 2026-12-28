#!/usr/bin/env python3
"""Unpack, pack, and enable SSH on Nokia EA0326* config backups.

Replaces the proprietary aarch64 `mkconfig` / `seama` utilities using
Python 3 standard library + OpenSSL CLI.

Format:
  - 52-byte Seama header:
      uint32 BE  magic       (0x5ea3a417)
      uint32 BE  meta_len    (4-byte aligned length of null-padded metadata)
      uint32 BE  payload_len (len(ciphertext) + 16)
      16 bytes   MD5(payload)
      meta_len   ASCII "<MODEL>_<HW_VERSION>" null-padded to 4-byte boundary
  - payload:
      OpenSSL `enc -aes-256-ecb -md sha256 -k <KEY>` ciphertext of backup.tar.gz
      + trailing 16-byte raw MD5(backup.tar.gz)
  - KEY:
      MD5("<MODEL>_<HW_VERSION>").hexdigest().upper()
"""
import argparse
import hashlib
import io
import struct
import subprocess
import sys
import tarfile

MAGIC = 0x5EA3A417


def key_for_model(model: str) -> str:
    return hashlib.md5(model.encode("ascii")).hexdigest().upper()


def parse_container(data: bytes) -> tuple[str, bytes, bytes]:
    if len(data) < 28:
        raise ValueError("File is too short to be a Seama config backup")
    magic, meta_len, payload_len = struct.unpack(">III", data[:12])
    if magic != MAGIC:
        raise ValueError(f"Unexpected magic {magic:#x} (expected {MAGIC:#x})")
    hdr_md5 = data[12:28]
    meta_end = 28 + meta_len
    meta = data[28:meta_end].rstrip(b"\x00").decode("ascii")
    payload = data[meta_end:]
    if len(payload) != payload_len:
        raise ValueError(f"Payload length mismatch: header={payload_len}, actual={len(payload)}")
    calc_md5 = hashlib.md5(payload).digest()
    if calc_md5 != hdr_md5:
        raise ValueError(f"Header MD5 mismatch: header={hdr_md5.hex()}, actual={calc_md5.hex()}")
    if len(payload) < 16:
        raise ValueError("Payload too short to contain trailing MD5")
    return meta, payload[:-16], payload[-16:]


def decrypt_payload(model: str, ciphertext: bytes, trailer_md5: bytes) -> bytes:
    key = key_for_model(model)
    r = subprocess.run(
        ["openssl", "enc", "-d", "-aes-256-ecb", "-md", "sha256", "-k", key],
        input=ciphertext,
        capture_output=True,
    )
    if r.returncode != 0:
        raise RuntimeError(f"OpenSSL decrypt failed: {r.stderr.decode(errors='replace').strip()}")
    plain_md5 = hashlib.md5(r.stdout).digest()
    if plain_md5 != trailer_md5:
        raise ValueError(f"Trailer MD5 mismatch: trailer={trailer_md5.hex()}, actual={plain_md5.hex()}")
    return r.stdout


def pack_container(plain_tgz: bytes, model: str) -> bytes:
    key = key_for_model(model)
    r = subprocess.run(
        ["openssl", "enc", "-e", "-aes-256-ecb", "-md", "sha256", "-k", key],
        input=plain_tgz,
        capture_output=True,
    )
    if r.returncode != 0:
        raise RuntimeError(f"OpenSSL encrypt failed: {r.stderr.decode(errors='replace').strip()}")
    payload = r.stdout + hashlib.md5(plain_tgz).digest()
    meta = model.encode("ascii")
    pad_len = (4 - (len(meta) % 4)) % 4
    meta_padded = meta + b"\x00" * pad_len
    header = (
        struct.pack(">III", MAGIC, len(meta_padded), len(payload))
        + hashlib.md5(payload).digest()
        + meta_padded
    )
    return header + payload


def cmd_info(args: argparse.Namespace) -> None:
    data = open(args.input, "rb").read()
    meta, ciphertext, trailer_md5 = parse_container(data)
    print(f"File:        {args.input} ({len(data)} bytes)")
    print(f"Model/HW:    {meta}")
    print(f"Derived key: {key_for_model(meta)}")
    print(f"Ciphertext:  {len(ciphertext)} bytes (header MD5 OK)")
    print(f"Trailer MD5: {trailer_md5.hex()}")
    plain = decrypt_payload(meta, ciphertext, trailer_md5)
    with tarfile.open(fileobj=io.BytesIO(plain), mode="r:gz") as tf:
        print(f"Plaintext:   {len(plain)} bytes, {len(tf.getmembers())} tar entries (trailer MD5 OK)")


def cmd_unpack(args: argparse.Namespace) -> None:
    data = open(args.input, "rb").read()
    meta, ciphertext, trailer_md5 = parse_container(data)
    plain = decrypt_payload(meta, ciphertext, trailer_md5)
    with open(args.output, "wb") as f:
        f.write(plain)
    print(f"Decrypted {meta} -> {args.output} ({len(plain)} bytes)")


def cmd_pack(args: argparse.Namespace) -> None:
    plain = open(args.input, "rb").read()
    blob = pack_container(plain, args.model)
    with open(args.output, "wb") as f:
        f.write(blob)
    print(f"Encrypted {args.model} -> {args.output} ({len(blob)} bytes)")


def cmd_enable_ssh(args: argparse.Namespace) -> None:
    data = open(args.input, "rb").read()
    meta, ciphertext, trailer_md5 = parse_container(data)
    plain = decrypt_payload(meta, ciphertext, trailer_md5)

    out_buf = io.BytesIO()
    changed: list[str] = []
    with tarfile.open(fileobj=io.BytesIO(plain), mode="r:gz") as tin, tarfile.open(
        fileobj=out_buf, mode="w:gz"
    ) as tout:
        for member in tin.getmembers():
            if member.isfile():
                extracted = tin.extractfile(member)
                if extracted is None:
                    continue
                content = extracted.read()
                if member.name == "etc/config/dropbear":
                    updated = content.replace(b"option enable '0'", b"option enable '1'")
                    if updated == content and b"option enable '1'" not in content:
                        raise RuntimeError("Could not find `option enable '0'` in etc/config/dropbear")
                    content = updated
                    changed.append(member.name)
                elif member.name == "etc/shadow":
                    lines = content.decode("utf-8").splitlines(keepends=True)
                    if not lines or not lines[0].startswith("root:"):
                        raise RuntimeError("Unexpected etc/shadow format (line 1 is not root)")
                    parts = lines[0].split(":")
                    parts[1] = ""
                    lines[0] = ":".join(parts)
                    content = "".join(lines).encode("utf-8")
                    changed.append(member.name)
                member.size = len(content)
                tout.addfile(member, io.BytesIO(content))
            else:
                tout.addfile(member)

    missing = {"etc/config/dropbear", "etc/shadow"} - set(changed)
    if missing:
        raise RuntimeError(f"Missing expected files in backup: {sorted(missing)}")

    new_blob = pack_container(out_buf.getvalue(), meta)
    # Round-trip self-check
    v_meta, v_ct, v_md5 = parse_container(new_blob)
    v_plain = decrypt_payload(v_meta, v_ct, v_md5)
    with tarfile.open(fileobj=io.BytesIO(v_plain), mode="r:gz") as tf:
        db = tf.extractfile("etc/config/dropbear").read().decode("utf-8")
        sh = tf.extractfile("etc/shadow").read().decode("utf-8").splitlines()[0]
        if "option enable '1'" not in db or not sh.startswith("root::"):
            raise RuntimeError("Round-trip verification failed")

    with open(args.output, "wb") as f:
        f.write(new_blob)
    print(f"Wrote verified SSH-enabled backup for {meta} -> {args.output} ({len(new_blob)} bytes)")
    print(f"  etc/shadow: {sh}")
    print("  etc/config/dropbear: option enable '1'")


def main() -> int:
    parser = argparse.ArgumentParser(description="Nokia EA0326* config backup tool (Seama + OpenSSL AES-256-ECB)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_info = sub.add_parser("info", help="Inspect header and verify decryption of a backup")
    p_info.add_argument("input")
    p_info.set_defaults(func=cmd_info)

    p_un = sub.add_parser("unpack", help="Decrypt a Nokia backup to a plain .tar.gz")
    p_un.add_argument("input")
    p_un.add_argument("output")
    p_un.set_defaults(func=cmd_unpack)

    p_pk = sub.add_parser("pack", help="Encrypt a plain .tar.gz into a Nokia backup")
    p_pk.add_argument("-m", "--model", required=True, help="Model/HW string, e.g. EA0326GTQ_3FE79221FAAA")
    p_pk.add_argument("input")
    p_pk.add_argument("output")
    p_pk.set_defaults(func=cmd_pack)

    p_ssh = sub.add_parser("enable-ssh", help="Enable dropbear SSH and clear root password in your own backup")
    p_ssh.add_argument("input")
    p_ssh.add_argument("output")
    p_ssh.set_defaults(func=cmd_enable_ssh)

    args = parser.parse_args()
    try:
        args.func(args)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
