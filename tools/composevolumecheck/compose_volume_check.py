#!/usr/bin/env python3
"""Normalize edilmiş iki yerel Compose JSON'undaki açık volume adını karşılaştırır.

Yalnız standart kütüphane kullanır; girdi dosyalarını yalnız okur.
Kök nesne/dizi derinliği 1'dir; her iç içe nesne/dizi derinliği bir artırır.
"""

import argparse
import json
import math
import os
import posixpath
import re
import stat
import sys


MAX_BYTES = 1_048_576
MAX_DEPTH = 64
MAX_INTEGER_DIGITS = 128

MESSAGES = {
    "arguments": "Argümanlar geçersiz. Kullanım için --help seçeneğini kullanın.",
    "read": "Girdi dosyası güvenli biçimde okunamadı veya düzenli dosya değil.",
    "size": "Girdi dosyası 1 MiB boyut sınırını aşıyor.",
    "encoding": "Girdi geçerli UTF-8 biçiminde değil.",
    "json": "Girdi geçerli ve desteklenen JSON biçiminde değil.",
    "duplicate": "JSON nesnesinde yinelenen anahtar bulundu.",
    "depth": "JSON kapsayıcı derinliği 64 sınırını aşıyor.",
    "number": "JSON sayısı desteklenen sonlu sayı sınırlarının dışında.",
    "shape": "Girdi yapısı seçilen karşılaştırma için yeterli değil.",
    "target": "Hedef yolu veya seçili servisin bağlama kayıtları belirsiz.",
    "unsupported": "Seçilen bağlama ya da volume tanımı desteklenen kapsamın dışında.",
    "name": "Seçilen bağlamanın açık volume adı çözülemedi.",
    "unexpected": "Karşılaştırma kontrollü olarak tamamlanamadı.",
}

LIMITATION = (
    " Bu sonuç fiziksel depolamayı, veri sağlamlığını veya güvenli güncellemeyi doğrulamaz."
)
SAME = "Seçilen bağlamanın açık volume adı iki girdide de aynı." + LIMITATION
DIFFERENT = "Seçilen bağlamanın açık volume adı girdiler arasında farklı." + LIMITATION


class ComparisonError(Exception):
    """Yalnız sabit, hassas veri içermeyen hata kodları taşır."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


class SafeParser(argparse.ArgumentParser):
    def error(self, message):
        # argparse'ın ham argüman veya dosya adı içeren açıklamasını yansıtma.
        raise ComparisonError("arguments")

    def format_help(self):
        return super().format_help().replace("usage:", "Kullanım:", 1)


def parse_arguments(argv):
    parser = SafeParser(
        prog="compose_volume_check.py",
        allow_abbrev=False,
        add_help=False,
        description=(
            "Amaçlanan önce/sonra bağlamlarında docker compose config --format json ile "
            "normalize edilmiş yerel JSON girdilerindeki tek açık volume adını karşılaştırır. "
            "Compose çağırmaz ve girdilerin normalizasyonunu kanıtlayamaz."
        ),
        epilog=(
            "Çıkış: aynı ad=0, farklı ad=1, karar verilemedi/hata=2. "
            "Dosya başına en fazla 1.048.576 bayt; kapsayıcı derinliği en fazla 64 "
            "(kök nesne/dizi=1); tamsayılarda işaret hariç en fazla 128 basamak. "
            "Bu sonuç fiziksel depolamayı, veri sağlamlığını veya güvenli güncellemeyi doğrulamaz."
        ),
    )
    parser._positionals.title = "Konumsal argümanlar"
    parser._optionals.title = "Seçenekler"
    parser.add_argument("-h", "--help", action="help", help="Bu yardım metnini göster ve çık")
    parser.add_argument("before", metavar="BEFORE", help="Önceki yerel JSON dosyası")
    parser.add_argument("after", metavar="AFTER", help="Sonraki yerel JSON dosyası")
    parser.add_argument("--service", required=True, metavar="SERVİS", help="İki girdideki aynı servis")
    parser.add_argument("--target", required=True, metavar="HEDEF", help="Aynı mutlak kanonik POSIX hedef")
    parser.add_argument("--json", action="store_true", help="Türkçe anahtarlarla JSON çıktı")
    # Yinelenen seçenekleri son değeri sessizce seçmek yerine belirsizlik say.
    for option in ("--service", "--target", "--json"):
        if sum(item == option or item.startswith(option + "=") for item in argv) > 1:
            raise ComparisonError("arguments")
    arguments = parser.parse_args(argv)
    if not arguments.service or not is_canonical_target(arguments.target):
        raise ComparisonError("arguments")
    return arguments


def is_canonical_target(value):
    return (
        isinstance(value, str)
        and value.startswith("/")
        and not value.startswith("//")
        and "\x00" not in value
        and not any(ord(character) < 32 or ord(character) == 127 or 0xD800 <= ord(character) <= 0xDFFF
                    for character in value)
        and posixpath.normpath(value) == value
    )


def is_supported_name(value):
    # Bilerek dar ASCII ad kümesi: interpolasyon, boşluk, kontrol ve surrogate yok.
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", value) is not None


def read_local_file(path):
    # NONBLOCK, FIFO'yu açarken beklememeyi; fstat yalnız düzenli dosyayı okumayı sağlar.
    # NOFOLLOW bulunan platformlarda son bileşeni sembolik bağ olan girdiyi de reddeder.
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
    flags |= getattr(os, "O_BINARY", 0)
    descriptor = None
    try:
        descriptor = os.open(path, flags)
        before = os.fstat(descriptor)
        if not stat.S_ISREG(before.st_mode):
            raise ComparisonError("read")
        if before.st_size > MAX_BYTES:
            raise ComparisonError("size")
        content = bytearray()
        while len(content) <= MAX_BYTES:
            chunk = os.read(descriptor, min(65_536, MAX_BYTES + 1 - len(content)))
            if not chunk:
                break
            content.extend(chunk)
        after = os.fstat(descriptor)
        if len(content) > MAX_BYTES or after.st_size > MAX_BYTES:
            raise ComparisonError("size")
        if (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (
            after.st_size, after.st_mtime_ns, after.st_ctime_ns
        ):
            raise ComparisonError("read")
        return bytes(content)
    except (OSError, ValueError):
        raise ComparisonError("read") from None
    finally:
        if descriptor is not None:
            os.close(descriptor)


def check_container_depth(text):
    depth = 0
    in_string = False
    escaped = False
    for character in text:
        if in_string:
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                in_string = False
        elif character == '"':
            in_string = True
        elif character in "[{":
            depth += 1
            if depth > MAX_DEPTH:
                raise ComparisonError("depth")
        elif character in "]}":
            depth -= 1


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ComparisonError("duplicate")
        result[key] = value
    return result


def bounded_integer(value):
    if len(value.lstrip("-")) > MAX_INTEGER_DIGITS:
        raise ComparisonError("number")
    return int(value)


def finite_float(value):
    number = float(value)
    if not math.isfinite(number):
        raise ComparisonError("number")
    return number


def reject_constant(value):
    raise ComparisonError("number")


def load_document(path):
    try:
        text = read_local_file(path).decode("utf-8", errors="strict")
    except UnicodeError:
        raise ComparisonError("encoding") from None
    check_container_depth(text)
    try:
        document = json.loads(
            text,
            object_pairs_hook=unique_object,
            parse_int=bounded_integer,
            parse_float=finite_float,
            parse_constant=reject_constant,
        )
    except (ValueError, RecursionError, OverflowError):
        raise ComparisonError("json") from None
    if not isinstance(document, dict):
        raise ComparisonError("shape")
    return document


def selected_mount(document, service, target):
    services = document.get("services")
    if not isinstance(services, dict) or not isinstance(services.get(service), dict):
        raise ComparisonError("shape")
    mounts = services[service].get("volumes")
    if not isinstance(mounts, list):
        raise ComparisonError("shape")
    seen_targets = set()
    selected = None
    for mount in mounts:
        if not isinstance(mount, dict):
            raise ComparisonError("target")
        kind = mount.get("type")
        known_keys = {
            "volume": {"type", "source", "target", "read_only", "volume", "consistency"},
            "bind": {"type", "source", "target", "read_only", "bind", "consistency"},
            "tmpfs": {"type", "target", "read_only", "tmpfs", "consistency"},
        }
        if not isinstance(kind, str) or kind not in known_keys or set(mount) - known_keys[kind]:
            raise ComparisonError("unsupported")
        mount_target = mount.get("target")
        # Tüm seçili servis hedefleri kanonik olmalı: alias çakışması sessizce geçilmez.
        if not is_canonical_target(mount_target) or mount_target in seen_targets:
            raise ComparisonError("target")
        seen_targets.add(mount_target)
        if mount_target == target:
            selected = mount
    if selected is None:
        raise ComparisonError("target")
    return selected


def resolve_name(document, service, target):
    mount = selected_mount(document, service, target)
    allowed_mount_keys = {"type", "source", "target", "read_only", "volume", "consistency"}
    if set(mount) - allowed_mount_keys or mount.get("type") != "volume":
        raise ComparisonError("unsupported")
    if "read_only" in mount and type(mount["read_only"]) is not bool:
        raise ComparisonError("unsupported")
    if "consistency" in mount and mount["consistency"] not in ("consistent", "cached", "delegated"):
        raise ComparisonError("unsupported")
    options = mount.get("volume", {})
    if not isinstance(options, dict) or set(options) - {"nocopy"}:
        raise ComparisonError("unsupported")
    if "nocopy" in options and type(options["nocopy"]) is not bool:
        raise ComparisonError("unsupported")
    source = mount.get("source")
    if not is_supported_name(source):
        raise ComparisonError("name")
    definitions = document.get("volumes")
    if not isinstance(definitions, dict) or source not in definitions:
        raise ComparisonError("name")
    definition = definitions[source]
    allowed_definition_keys = {"name", "driver", "driver_opts", "external", "labels"}
    if not isinstance(definition, dict) or set(definition) - allowed_definition_keys:
        raise ComparisonError("unsupported")
    if "external" in definition and definition["external"] is not False:
        raise ComparisonError("unsupported")
    if "driver" in definition and definition["driver"] != "local":
        raise ComparisonError("unsupported")
    if "driver_opts" in definition and (
        not isinstance(definition["driver_opts"], dict) or definition["driver_opts"]
    ):
        raise ComparisonError("unsupported")
    if "labels" in definition and (
        not isinstance(definition["labels"], dict)
        or any(not isinstance(value, str) for value in definition["labels"].values())
    ):
        raise ComparisonError("unsupported")
    name = definition.get("name")
    if not is_supported_name(name):
        raise ComparisonError("name")
    return name


def emit_result(code, message, json_mode):
    if json_mode:
        status = {0: "aynı", 1: "farklı", 2: "karar_verilemedi"}[code]
        output = json.dumps(
            {"durum": status, "çıkış_kodu": code, "ileti": message},
            ensure_ascii=False,
            separators=(",", ":"),
        )
        print(output)
    else:
        print(message, file=sys.stderr if code == 2 else sys.stdout)


def main(argv=None):
    values = list(sys.argv[1:] if argv is None else argv)
    json_mode = any(value == "--json" or value.startswith("--json=") for value in values)
    try:
        arguments = parse_arguments(values)
        before = load_document(arguments.before)
        after = load_document(arguments.after)
        first_name = resolve_name(before, arguments.service, arguments.target)
        second_name = resolve_name(after, arguments.service, arguments.target)
        code = 0 if first_name == second_name else 1
        message = SAME if code == 0 else DIFFERENT
    except ComparisonError as error:
        code, message = 2, MESSAGES.get(error.reason, MESSAGES["unexpected"])
    except (Exception, KeyboardInterrupt):
        # Dosya yolları, girdiler ve bilinmeyen hata metinleri asla yansıtılmaz.
        code, message = 2, MESSAGES["unexpected"]
    try:
        emit_result(code, message, json_mode)
    except (OSError, UnicodeError):
        return 2
    return code


if __name__ == "__main__":
    sys.exit(main())
