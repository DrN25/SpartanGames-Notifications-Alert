"""Canonical category tiering, brand normalization, and MPN normalization."""

import re

HIGH_PRIORITY_CATEGORIES = {
    "MEMORIAS RAM",
    "TARJETAS DE VIDEO / DISPOSITIVOS DE VIDEO",
}

CORE_CATEGORIES = {
    "NOTEBOOKS LAPTOPS PORTATILES",
    "COMPUTADORAS DESKTOP",
    "MOTHERBOARDS (PLACAS BASE)",
    "SERVIDORES",
    "MONITORES",
    "MEMORIAS RAM",
    "REDES LAN/WAN, PRODUCTOS",
    "CPUS (MICROPROCESADORES)",
    "UNIDADES DE DISCO SOLIDO (SSD)",
    "CASES (CAJAS) PARA PC",
    "TARJETAS DE VIDEO / DISPOSITIVOS DE VIDEO",
    "REDES INALAMBRICAS",
    "CASES, FUENTE PARA",
    "FAN COOLER PARA CPU",
    "STORAGE",
    "DISCOS DUROS INTERNOS",
    "DISCOS DUROS EXTERNOS",
    "BAREBONES",
    "CDROM / DVD / BLU RAY DRIVES",
}

EXTENDED_CATEGORIES = {
    "UPS / ESTABILIZADORES / ACCESORIOS DE UPS",
    "MOUSE, TRACKBALL, PUNTEROS",
    "MEMORIAS FLASH",
    "TABLETS / LENTES VR / CALCULADORAS",
    "IMPRESORAS",
    "AUDIO",
    "MOCHILAS / ACCESORIOS DE VIAJE",
    "IMAGENES, DISPOSITIVOS DE",
    "TECLADOS",
    "NOTEBOOK , ACCESORIOS DE",
    "IMPRESION DE MANUALIDADES",
    "DIGITAL SIGNAGE",
    "TABLETS, ACCESORIOS DE",
    "CABLEADO ESTRUCTURADO",
    "TELEFONOS CELULARES",
    "MONITORES, ACCESORIOS y RACKS DE",
    "SMART HOME",
    "CAMARAS DE VIDEOCONFERENCIA",
    "TELEVISORES",
    "CONSOLAS PARA VIDEOJUEGOS",
}

SOFTWARE_CATEGORIES = {
    "SOFTWARE",
    "MICROSOFT, O/S SOFTWARE",
    "MICROSOFT, CSP CLOUD SERVICE PROVIDER",
    "MICROSOFT, LICENCIAS VIRTUALES",
}

TIER_POINTS = {
    "core": 5,
    "extended": 2,
    "software": 1,
    "accessories_other": 0,
}

HIGH_PRIORITY_POINTS = 10


def is_high_priority_hardware(category_name: str | None, title: str | None = None) -> bool:
    """Return True for high-priority RAM modules and dedicated Graphics/Video Cards."""
    cat = (category_name or "").strip().upper()
    if cat in HIGH_PRIORITY_CATEGORIES:
        return True
    if any(k in cat for k in ("MEMORIA RAM", "MEMORIAS RAM", "VIDEO CARD", "GRAPHICS CARD", "SYSTEM MEMORY")):
        return True
    # Avoid matching complete systems/laptops whose titles mention GPU/RAM specs
    if cat and cat not in ("REPUESTOS", "COMPONENTES", "OTROS"):
        return False
    up_title = (title or "").strip().upper()
    if not up_title:
        return False
    if any(sys_kw in up_title for sys_kw in ("NB ", "NOTEBOOK", "LAPTOP", "AIO ", "ALL IN ONE", "PC ", "DESKTOP")):
        return False
    return any(
        kw in up_title
        for kw in ("DDR4", "DDR5", "SODIMM", "UDIMM", "MEMORIA RAM", "RTX ", "RX ", "RADEON", "GEFORCE")
    )

# Deltron splits sub-lines ("LENOVO - IDEA", "HP COMERCIAL"), while Ingram uses canonical vendor names.
_BRAND_PREFIXES = (
    ("LENOVO", "LENOVO"),
    ("HP ENTERPRISE", "HPE"),
    ("HPE", "HPE"),
    ("HP ", "HP"),
    ("HEWLETT PACKARD", "HP"),
    ("ASUS", "ASUS"),
    ("EPSON", "EPSON"),
    ("ADVANCE", "ADVANCE"),
    ("KINGSTON", "KINGSTON"),
    ("DELL", "DELL"),
    ("ACER", "ACER"),
    ("MSI", "MSI"),
    ("GIGABYTE", "GIGABYTE"),
    ("LOGITECH", "LOGITECH"),
    ("SAMSUNG", "SAMSUNG"),
    ("LG", "LG"),
    ("TEROS", "TEROS"),
    ("INTEL", "INTEL"),
    ("AMD", "AMD"),
    ("NVIDIA", "NVIDIA"),
    ("WESTERN DIGITAL", "WD"),
    ("WD", "WD"),
    ("SEAGATE", "SEAGATE"),
    ("ADATA", "ADATA"),
    ("TP-LINK", "TPLINK"),
    ("UBIQUITI", "UBIQUITI"),
    ("MIKROTIK", "MIKROTIK"),
    ("CISCO", "CISCO"),
    ("MICROSOFT", "MICROSOFT"),
    ("APC", "APC"),
    ("CDP", "CDP"),
    ("FORZA", "FORZA"),
    ("XIAOMI", "XIAOMI"),
    ("CANON", "CANON"),
    ("BROTHER", "BROTHER"),
    ("KASPERSKY", "KASPERSKY"),
    ("COUGAR", "COUGAR"),
)


def classify_category_tier(category_name: str | None) -> str:
    """Map distributor category names into one of the four priority tiers."""
    if not category_name:
        return "accessories_other"
    upper = category_name.strip().upper()
    if upper in CORE_CATEGORIES:
        return "core"
    if upper in EXTENDED_CATEGORIES:
        return "extended"
    if upper in SOFTWARE_CATEGORIES:
        return "software"

    # Fallback substring matching for Ingram or future distributors
    if any(k in upper for k in ("REPUESTO", "SUMINISTRO", "SPARE", "CABLE", "ACCESORIO", "ACCESSORY")):
        return "accessories_other"
    if any(k in upper for k in ("NOTEBOOK", "LAPTOP", "DESKTOP", "SERVER", "MONITOR", "MEMORY", "SOLID STATE", "SSD", "PROCESSOR", "MOTHERBOARD", "GRAPHICS", "NETWORK", "STORAGE", "HARD DRIVE")):
        return "core"
    if any(k in upper for k in ("PRINTER", "UPS", "MOUSE", "KEYBOARD", "AUDIO", "TABLET", "FLASH", "PROJECTOR", "SCANNER")):
        return "extended"
    if any(k in upper for k in ("SOFTWARE", "LICENSE", "CLOUD", "SUBSCRIPTION")):
        return "software"
    return "accessories_other"


def normalize_brand(brand_raw: str | None) -> str:
    """Normalize distributor brand variants into a canonical brand token."""
    if not brand_raw:
        return ""
    clean = re.sub(r"\s+", " ", brand_raw.strip().upper())
    for prefix, canonical in _BRAND_PREFIXES:
        if clean == prefix or clean.startswith(prefix):
            return canonical
    return re.sub(r"[^A-Z0-9]+", "", clean.split(" - ")[0])


def normalize_mpn(mpn_raw: str | None) -> str:
    """Normalize a manufacturer part number while preserving regional suffixes like #ABM."""
    if not mpn_raw:
        return ""
    clean = mpn_raw.strip().upper()
    # Keep alphanumeric and '#' (to distinguish #ABA vs #ABM keyboard layouts), strip separators
    return re.sub(r"[\s\-/_.]+", "", clean)
