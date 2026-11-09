"""
Build one inventory per simulated Linux OS from the official package indexes
of its distribution, so that a Debian machine carries Debian packages and a
Rocky machine Rocky packages.

The package names come from the base inventories (files/debian_inventory.json,
files/rhel_inventory.json, a desktop install); each one takes the version,
source package and architecture its distribution shipped at release time, and
the packages a distribution does not have are left out. The hardware sections
are kept from the base inventory.

Two inventories per OS:
- <os>_inventory.json: the release versions, no update; the machine carries
  the vulnerabilities that later updates fixed;
- <os>-updated_inventory.json: the newest versions of the updates and
  security repositories, as on a machine kept up to date.

    python3 tools/build_inventories.py [os ...]

Needs network access. CentOS Stream publishes a zstd index: pip install
zstandard to build it. The generated files are committed; run again only to
change the OS list.
"""

import copy
import gzip
import io
import json
import lzma
import re
import sys
import urllib.request
import xml.etree.ElementTree as ElementTree
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "files"

UBUNTU = "http://archive.ubuntu.com/ubuntu/dists/{dist}/{component}/binary-amd64/Packages.gz"
UBUNTU_SECURITY = (
    "http://security.ubuntu.com/ubuntu/dists/{dist}-security/{component}/"
    "binary-amd64/Packages.gz"
)
# Debian point releases replace the packages of a suite: the snapshot of the
# point release day gives the versions of that release
DEBIAN = (
    "https://snapshot.debian.org/archive/debian/{date}/dists/{dist}/main/"
    "binary-amd64/Packages.xz"
)
DEBIAN_CURRENT = "https://deb.debian.org/debian/dists/{dist}/main/binary-amd64/Packages.xz"
DEBIAN_SECURITY = (
    "https://security.debian.org/debian-security/dists/{dist}-security/main/"
    "binary-amd64/Packages.xz"
)
ROCKY = "https://dl.rockylinux.org/vault/rocky/{release}/{repo}/x86_64/os/"
CENTOS = "https://vault.centos.org/{release}/{repo}/x86_64/os/"
STREAM = "https://mirror.stream.centos.org/9-stream/{repo}/x86_64/os/"
FEDORA = (
    "https://archives.fedoraproject.org/pub/archive/fedora/linux/releases/"
    "{release}/Everything/x86_64/os/"
)

# Inventory name: (base, os-release, package indexes)
DISTRIBUTIONS = {
    "ubuntu-22.04": (
        "debian",
        {"ID": "ubuntu", "ID_LIKE": "debian", "VERSION_ID": "22.04", "CODENAME": "jammy",
         "RUNNING_KERNEL": "5.15.0-91-generic"},
        [UBUNTU.format(dist="jammy", component=c) for c in ("main", "universe")],
    ),
    "ubuntu-20.04": (
        "debian",
        {"ID": "ubuntu", "ID_LIKE": "debian", "VERSION_ID": "20.04", "CODENAME": "focal",
         "RUNNING_KERNEL": "5.4.0-169-generic"},
        [UBUNTU.format(dist="focal", component=c) for c in ("main", "universe")],
    ),
    # 12.4: 2023-12-10
    "debian-12": (
        "debian",
        {"ID": "debian", "ID_LIKE": "", "VERSION_ID": "12", "CODENAME": "bookworm",
         "RUNNING_KERNEL": "6.1.0-17-amd64"},
        [DEBIAN.format(date="20231211T000000Z", dist="bookworm")],
    ),
    # 11.2: 2021-12-18
    "debian-11": (
        "debian",
        {"ID": "debian", "ID_LIKE": "", "VERSION_ID": "11", "CODENAME": "bullseye",
         "RUNNING_KERNEL": "5.10.0-27-amd64"},
        [DEBIAN.format(date="20211219T000000Z", dist="bullseye")],
    ),
    # Red Hat repositories are not public: Rocky rebuilds RHEL bit for bit
    "rhel-9": (
        "rhel",
        {"ID": "rhel", "ID_LIKE": "fedora", "VERSION_ID": "9.3", "CODENAME": "",
         "RUNNING_KERNEL": "5.14.0-362.8.1.el9_3.x86_64"},
        [ROCKY.format(release="9.3", repo=r) for r in ("BaseOS", "AppStream")],
    ),
    "centos-stream-9": (
        "rhel",
        {"ID": "centos", "ID_LIKE": "rhel fedora", "VERSION_ID": "9", "CODENAME": "",
         "RUNNING_KERNEL": "5.14.0-391.el9.x86_64"},
        [STREAM.format(repo=r) for r in ("BaseOS", "AppStream")],
    ),
    "centos-8": (
        "rhel",
        {"ID": "centos", "ID_LIKE": "rhel fedora", "VERSION_ID": "8", "CODENAME": "",
         "RUNNING_KERNEL": "4.18.0-348.7.1.el8_5.x86_64"},
        [CENTOS.format(release="8.5.2111", repo=r) for r in ("BaseOS", "AppStream")],
    ),
    "rocky-8": (
        "rhel",
        {"ID": "rocky", "ID_LIKE": "rhel centos fedora", "VERSION_ID": "8.5", "CODENAME": "",
         "RUNNING_KERNEL": "4.18.0-348.el8.0.2.x86_64"},
        [ROCKY.format(release="8.5", repo=r) for r in ("BaseOS", "AppStream")],
    ),
    **{
        f"fedora-{release}": (
            "rhel",
            {"ID": "fedora", "ID_LIKE": "", "VERSION_ID": str(release), "CODENAME": "",
             "RUNNING_KERNEL": kernel},
            [FEDORA.format(release=release)],
        )
        for release, kernel in (
            (39, "6.5.6-300.fc39.x86_64"),
            (38, "6.2.9-300.fc38.x86_64"),
            (37, "6.0.7-301.fc37.x86_64"),
        )
    },
}

FEDORA_UPDATES = (
    "https://archives.fedoraproject.org/pub/archive/fedora/linux/updates/"
    "{release}/Everything/x86_64/"
)


def _ubuntu_updated(dist):
    return [
        url.format(dist=d, component=c)
        for url, d in ((UBUNTU, dist), (UBUNTU, f"{dist}-updates"), (UBUNTU_SECURITY, dist))
        for c in ("main", "universe")
    ]


# Indexes of a machine kept up to date: the newest version of each package
UPDATED = {
    "ubuntu-22.04": _ubuntu_updated("jammy"),
    "ubuntu-20.04": _ubuntu_updated("focal"),
    "debian-12": [DEBIAN_CURRENT.format(dist="bookworm"), DEBIAN_SECURITY.format(dist="bookworm")],
    "debian-11": [DEBIAN_CURRENT.format(dist="bullseye"), DEBIAN_SECURITY.format(dist="bullseye")],
    # The vaults keep the updates published during the minor release
    "rhel-9": DISTRIBUTIONS["rhel-9"][2],
    "centos-stream-9": DISTRIBUTIONS["centos-stream-9"][2],
    "centos-8": DISTRIBUTIONS["centos-8"][2],
    "rocky-8": DISTRIBUTIONS["rocky-8"][2],
    **{
        f"fedora-{release}": [FEDORA.format(release=release), FEDORA_UPDATES.format(release=release)]
        for release in (39, 38, 37)
    },
}

_NUMBERS = re.compile(r"^(?:\d+:)?(\d+)(?:\.(\d+))?(?:\.(\d+))?")


def fetch(url):
    print("  " + url, flush=True)
    request = urllib.request.Request(url, headers={"User-Agent": "ocs-loadtest"})
    with urllib.request.urlopen(request, timeout=600) as response:
        return response.read()


def decompress(url, data):
    if url.endswith(".gz"):
        return gzip.decompress(data)
    if url.endswith(".xz"):
        return lzma.decompress(data)
    if url.endswith(".zst"):
        try:
            import zstandard
        except ImportError:
            sys.exit(f"{url}: pip install zstandard to read a zstd index")
        reader = zstandard.ZstdDecompressor().stream_reader(io.BytesIO(data))
        return reader.read()
    return data


def numbers(version):
    """(major, minor, patch) of the upstream version, "" when absent."""
    match = _NUMBERS.match(version)
    return tuple(part or "" for part in match.groups()) if match else ("", "", "")


# Debian family


def _dpkg_order(char):
    if char == "~":
        return -1
    if char.isdigit():
        return 0
    if char.isalpha():
        return ord(char)
    return ord(char) + 256


def _dpkg_part(left, right):
    while left or right:
        a = re.match(r"\D*", left).group(0)
        b = re.match(r"\D*", right).group(0)
        for x, y in zip(a + "\0" * len(b), b + "\0" * len(a)):
            x_order = _dpkg_order(x) if x != "\0" else 0
            y_order = _dpkg_order(y) if y != "\0" else 0
            if x_order != y_order:
                return -1 if x_order < y_order else 1
        left, right = left[len(a):], right[len(b):]
        a = re.match(r"\d*", left).group(0)
        b = re.match(r"\d*", right).group(0)
        if int(a or 0) != int(b or 0):
            return -1 if int(a or 0) < int(b or 0) else 1
        left, right = left[len(a):], right[len(b):]
    return 0


def dpkg_compare(left, right):
    """dpkg --compare-versions: -1, 0 or 1."""

    def split(version):
        epoch, _, rest = version.rpartition(":") if ":" in version else ("0", "", version)
        upstream, _, revision = rest.rpartition("-") if "-" in rest else (rest, "", "0")
        return int(epoch or 0), upstream, revision

    (e1, u1, r1), (e2, u2, r2) = split(left), split(right)
    if e1 != e2:
        return -1 if e1 < e2 else 1
    return _dpkg_part(u1, u2) or _dpkg_part(r1, r2)


def deb_index(urls, newest=False):
    """
    {package: fields} of the Packages files: the first index first, or the
    newest version when newest.
    """
    packages = {}
    for url in urls:
        text = decompress(url, fetch(url)).decode("utf-8", "replace")
        for stanza in text.split("\n\n"):
            fields, key = {}, None
            for line in stanza.splitlines():
                if line[:1] in (" ", "\t") and key:
                    continue
                key, _, value = line.partition(":")
                fields[key] = value.strip()
            name = fields.get("Package")
            if not name:
                continue
            known = packages.get(name)
            if known is None or (
                newest and dpkg_compare(fields["Version"], known["Version"]) > 0
            ):
                packages[name] = fields
    return packages


def deb_package(item, fields):
    """The base item with the distribution's package."""
    version = fields["Version"]
    source, _, source_version = fields.get("Source", "").partition(" ")
    source = source or fields["Package"]
    source_version = source_version.strip("()") or version
    major, minor, patch = numbers(version)
    size = fields.get("Installed-Size", "")
    values = {
        "PUBLISHER": fields.get("Homepage", ""),
        "VERSION": version,
        "COMMENTS": fields.get("Description", ""),
        "FILE SIZE": str(int(size) * 1024) if size.isdigit() else "",
        "MAJOR": major,
        "MINOR": minor,
        "PATCH": patch,
        "SOURCE": source,
        "SOURCE VERSION": source_version,
    }
    if fields.get("Architecture") == "all":
        values["ARCHITECTURE"] = "all"
    # The dpkg template prints a space before each value
    return {**item, **{key: f" {value}" for key, value in values.items()}}


# RPM family

_RPM_SEGMENTS = re.compile(r"\d+|[a-zA-Z]+|~|\^")


def rpmvercmp(left, right):
    if left == right:
        return 0
    a, b = _RPM_SEGMENTS.findall(left), _RPM_SEGMENTS.findall(right)
    while a or b:
        if (a and a[0] == "~") or (b and b[0] == "~"):
            if not (a and a[0] == "~"):
                return 1
            if not (b and b[0] == "~"):
                return -1
            a, b = a[1:], b[1:]
            continue
        if not a or not b:
            return 1 if a else -1
        x, y = a.pop(0), b.pop(0)
        if x.isdigit() != y.isdigit():
            return 1 if x.isdigit() else -1
        if x.isdigit():
            x, y = int(x), int(y)
        if x != y:
            return 1 if x > y else -1
    return 0


def evr_key(package):
    from functools import cmp_to_key

    def compare(left, right):
        for field in ("epoch", "ver", "rel"):
            result = rpmvercmp(left[field], right[field])
            if result:
                return result
        return 0

    return cmp_to_key(compare)(package)


def rpm_index(urls, newest=False):
    """
    {(name, arch): package} of the repositories: the oldest version, the
    release one, or the newest when newest.
    """
    common = "{http://linux.duke.edu/metadata/common}"
    rpm = "{http://linux.duke.edu/metadata/rpm}"
    repo = "{http://linux.duke.edu/metadata/repo}"
    packages = {}
    for base in urls:
        repomd = ElementTree.fromstring(fetch(base + "repodata/repomd.xml"))
        location = next(
            data.find(f"{repo}location").get("href")
            for data in repomd.findall(f"{repo}data")
            if data.get("type") == "primary"
        )
        url = base + location
        primary = decompress(url, fetch(url))
        for _, element in ElementTree.iterparse(io.BytesIO(primary)):
            if element.tag != f"{common}package":
                continue
            version = element.find(f"{common}version")
            fmt = element.find(f"{common}format")
            package = {
                "name": element.findtext(f"{common}name"),
                "arch": element.findtext(f"{common}arch"),
                "epoch": version.get("epoch") or "0",
                "ver": version.get("ver"),
                "rel": version.get("rel"),
                "summary": element.findtext(f"{common}summary") or "",
                "url": element.findtext(f"{common}url") or "",
                "size": element.find(f"{common}size").get("installed"),
                "vendor": fmt.findtext(f"{rpm}vendor") or "",
                "sourcerpm": fmt.findtext(f"{rpm}sourcerpm") or "",
            }
            element.clear()
            if package["arch"] == "src":
                continue
            key = (package["name"], package["arch"])
            if key not in packages:
                packages[key] = package
            elif newest and evr_key(package) > evr_key(packages[key]):
                packages[key] = package
            elif not newest and evr_key(package) < evr_key(packages[key]):
                packages[key] = package
    return packages


def rpm_package(item, package):
    epoch = "" if package["epoch"] == "0" else f"{package['epoch']}:"
    version = f"{epoch}{package['ver']}-{package['rel']}"
    # name-version-release.src.rpm
    source = package["sourcerpm"].rsplit("-", 2)[0] or package["name"]
    major, minor, patch = numbers(package["ver"])
    return {
        **item,
        "PUBLISHER": package["vendor"],
        "VERSION": version,
        "COMMENTS": package["summary"],
        "FILE SIZE": package["size"] or "",
        "ARCHITECTURE": package["arch"],
        "MAJOR": major,
        "MINOR": minor,
        "PATCH": patch,
        "SOURCE": source,
        "SOURCE VERSION": version,
    }


def rpm_lookup(index, item):
    name = item["NAME"].strip()
    wanted = item.get("ARCHITECTURE", "").strip()
    for arch in (wanted, "x86_64", "noarch"):
        if (name, arch) in index:
            return index[(name, arch)]
    return None


# Kernel meta packages: their dependency names the release's kernel image
DEB_KERNEL_META = ("linux-image-generic", "linux-image-amd64")
RPM_KERNELS = ("kernel-core", "kernel")


def deb_kernel(index, template):
    """
    The release's kernel packages, built on a base item, and the running
    kernel they make: the base inventory's kernel is another distribution's.
    """
    for meta in DEB_KERNEL_META:
        fields = index.get(meta)
        if not fields:
            continue
        depends = [d.strip().split(" ")[0] for d in fields.get("Depends", "").split(",")]
        image = next((d for d in depends if d.startswith("linux-image-")), None)
        if not image or image not in index:
            continue
        names = [meta, image]
        modules = image.replace("linux-image-", "linux-modules-", 1)
        if modules in index:
            names.append(modules)
        items = [
            deb_package({**template, "NAME": f" {n}", "ARCHITECTURE": " amd64"}, index[n])
            for n in names
        ]
        return items, image[len("linux-image-"):]
    return [], ""


def build(name, updated=False):
    base, os_release, urls = DISTRIBUTIONS[name]
    if updated:
        urls = UPDATED[name]
    target = f"{name}-updated" if updated else name
    print(target, flush=True)
    with open(ROOT / f"{base}_inventory.json", encoding="utf-8") as handle:
        data = json.load(handle)
    inventory = data["template_inventory"]
    software = []
    if base == "debian":
        index = deb_index(urls, newest=updated)
        template = inventory["SOFTWARES"][0]
        for item in inventory["SOFTWARES"]:
            package = item["NAME"].strip().split(":")[0]
            # The release's kernel is added below
            if package.startswith(("linux-image-", "linux-modules-", "linux-headers-")):
                continue
            fields = index.get(package)
            if fields:
                software.append(deb_package(item, fields))
        kernel, running = deb_kernel(index, template)
        software.extend(kernel)
    else:
        index = rpm_index(urls, newest=updated)
        running = ""
        for item in inventory["SOFTWARES"]:
            package = rpm_lookup(index, item)
            if package:
                software.append(rpm_package(item, package))
                if package["name"] in RPM_KERNELS and not running:
                    running = f"{package['ver']}-{package['rel']}.{package['arch']}"
    # A base package installed in several versions (kernels) is one package
    # of the release
    unique = {}
    for item in software:
        key = tuple(str(item.get(k, "")).strip() for k in ("NAME", "ARCHITECTURE", "VERSION"))
        unique.setdefault(key, item)
    software = list(unique.values())
    inventory["SOFTWARES"] = software
    os_release = copy.deepcopy(os_release)
    if running:
        os_release["RUNNING_KERNEL"] = running
    inventory["OS RELEASE"] = [os_release]
    with open(ROOT / f"{target}_inventory.json", "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent="\t", ensure_ascii=False)
    print(
        f"  {len(software)} packages of {len(index)} in the index,"
        f" running kernel {os_release['RUNNING_KERNEL']}",
        flush=True,
    )


if __name__ == "__main__":
    for name in sys.argv[1:] or DISTRIBUTIONS:
        build(name)
        build(name, updated=True)
