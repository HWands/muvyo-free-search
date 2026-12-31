#!/usr/bin/env python3
"""把私有插件源码目录打包并 AES-256-GCM 加密，供 GitHub Actions 每日自动更新时临时恢复。

仓库公开、源码不公开：`private/src.tar.gz.enc` 是加密后的源码归档，密钥只放在
GitHub Actions Secret `MUVYO_SRC_KEY` 和本机仓库外的密钥文件（默认 ~/.muvyo/src.key）。

用法：
    python scripts/src_archive.py keygen            # 生成随机密钥（base64 32 字节），打印到标准输出
    python scripts/src_archive.py encrypt --src src --out private/src.tar.gz.enc --key "$KEY"
    python scripts/src_archive.py decrypt --archive private/src.tar.gz.enc --dest src --key "$KEY"
    python scripts/src_archive.py pack --src src --key-file ~/.muvyo/src.key   # 密钥文件方式
"""
import argparse
import base64
import io
import os
import sys
import tarfile
from pathlib import Path

MAGIC = b"MUVYOSRC1"


def load_key(text):
    text = (text or "").strip()
    if not text:
        raise SystemExit("缺少密钥：用 --key 或环境变量 MUVYO_SRC_KEY 提供")
    raw = base64.b64decode(text)
    if len(raw) not in (16, 24, 32):
        raise SystemExit("密钥长度不正确：需要 base64 编码的 32 字节随机数")
    return raw


def encrypt_bytes(data, key_bytes):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    nonce = os.urandom(12)
    return MAGIC + nonce + AESGCM(key_bytes).encrypt(nonce, data, MAGIC)


def decrypt_bytes(blob, key_bytes):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if not blob.startswith(MAGIC) or len(blob) < len(MAGIC) + 12:
        raise SystemExit("归档格式不正确（缺少 MUVYOSRC1 头）")
    nonce = blob[len(MAGIC):len(MAGIC) + 12]
    return AESGCM(key_bytes).decrypt(nonce, blob[len(MAGIC) + 12:], MAGIC)


def pack_tar(src_dir):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for path in sorted(Path(src_dir).rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts:
                tar.add(str(path), arcname=str(Path(path.relative_to(src_dir)).as_posix()))
    return buf.getvalue()


def unpack_tar(data, dest_dir):
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        for member in tar.getmembers():
            name = member.name
            if name.startswith("/") or ".." in Path(name).parts:
                raise SystemExit("归档包含非法路径：" + name)
        if hasattr(tarfile, "data_filter"):
            tar.extractall(dest, filter="data")
        else:
            tar.extractall(dest)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("keygen")

    for name in ("encrypt", "pack"):
        p = sub.add_parser(name)
        p.add_argument("--src", default="src")
        p.add_argument("--out", default="private/src.tar.gz.enc")
        p.add_argument("--key", default="")
        p.add_argument("--key-file", default="")

    for name in ("decrypt", "unpack"):
        p = sub.add_parser(name)
        p.add_argument("--archive", default="private/src.tar.gz.enc")
        p.add_argument("--dest", default="src")
        p.add_argument("--key", default="")
        p.add_argument("--key-file", default="")

    args = ap.parse_args()
    if args.cmd == "keygen":
        print(base64.b64encode(os.urandom(32)).decode("ascii"))
        return 0

    def get_key():
        key_text = args.key or os.environ.get("MUVYO_SRC_KEY", "")
        if not key_text and args.key_file:
            key_text = Path(args.key_file).expanduser().read_text(encoding="utf-8")
        return load_key(key_text)

    if args.cmd in ("encrypt", "pack"):
        data = pack_tar(args.src)
        blob = encrypt_bytes(data, get_key())
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(blob)
        print(f"已加密 {len(data)} 字节源码 -> {out}（{len(blob)} 字节）")
    elif args.cmd in ("decrypt", "unpack"):
        blob = Path(args.archive).read_bytes()
        data = decrypt_bytes(blob, get_key())
        unpack_tar(data, args.dest)
        print(f"已解密 {args.archive} -> {args.dest}/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
