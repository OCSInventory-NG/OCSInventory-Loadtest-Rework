from locust import HttpUser, task, between
from common.auth import Auth
import copy
import json
import random
import uuid


class AssetCollectionAPITest(HttpUser):
    wait_time = between(1, 5)
    # Share of Linux machines kept up to date; the others run the release
    # versions of their distribution (tools/build_inventories.py)
    UPDATED_SHARE = 0.8
    token = None
    assets = None
    os_options = {
        "windows": [
            {"name": "Windows 10 Pro", "version": "10.0.19045.3930", "build": "22H2"},
            {
                "name": "Windows 11 Enterprise",
                "version": "11.0.22621.2715",
                "build": "22H2",
            },
            {
                "name": "Windows Server 2022",
                "version": "10.0.20348.2227",
                "build": "21H2",
            },
            {
                "name": "Windows 10 Education",
                "version": "10.0.19044.3448",
                "build": "21H2",
            },
            {"name": "Windows 11 Pro", "version": "11.0.22621.3235", "build": "23H2"},
            {
                "name": "Windows Server 2019",
                "version": "10.0.17763.253",
                "build": "1809",
            },
            {
                "name": "Windows Server 2016",
                "version": "10.0.14393.4583",
                "build": "1607",
            },
        ],
        "debian": [
            {
                "name": "Ubuntu 22.04 LTS",
                "version": "22.04.3",
                "distribution": "Jammy Jellyfish",
                "os_release": ("ubuntu", "debian", "22.04", "jammy"),
                "kernel": "5.15.0-91-generic",
                "origin": "Ubuntu",
                "inventory": "ubuntu-22.04",
            },
            {
                "name": "Ubuntu 20.04 LTS",
                "version": "20.04.4",
                "distribution": "Focal Fossa",
                "os_release": ("ubuntu", "debian", "20.04", "focal"),
                "kernel": "5.4.0-169-generic",
                "origin": "Ubuntu",
                "inventory": "ubuntu-20.04",
            },
            {
                "name": "Debian 12",
                "version": "12.4",
                "distribution": "Bookworm",
                "os_release": ("debian", "", "12", "bookworm"),
                "kernel": "6.1.0-17-amd64",
                "origin": "Debian",
                "inventory": "debian-12",
            },
            {
                "name": "Debian 11",
                "version": "11.2",
                "distribution": "Bullseye",
                "os_release": ("debian", "", "11", "bullseye"),
                "kernel": "5.10.0-27-amd64",
                "origin": "Debian",
                "inventory": "debian-11",
            },
        ],
        "rhel": [
            {
                "name": "Red Hat Enterprise Linux 9.3",
                "version": "9.3",
                "distribution": "Plow",
                "os_release": ("rhel", "fedora", "9.3", ""),
                "kernel": "5.14.0-362.8.1.el9_3.x86_64",
                "origin": "Red Hat, Inc.",
                "inventory": "rhel-9",
            },
            {
                "name": "CentOS Stream 9",
                "version": "9",
                "distribution": "Stream",
                "os_release": ("centos", "rhel fedora", "9", ""),
                "kernel": "5.14.0-391.el9.x86_64",
                "origin": "CentOS",
                "inventory": "centos-stream-9",
            },
            {
                "name": "CentOS 8",
                "version": "8.5",
                "distribution": "CentOS",
                "os_release": ("centos", "rhel fedora", "8", ""),
                "kernel": "4.18.0-348.7.1.el8_5.x86_64",
                "origin": "CentOS",
                "inventory": "centos-8",
            },
            {
                "name": "Fedora 39",
                "version": "39",
                "distribution": "Thirty Nine",
                "os_release": ("fedora", "", "39", ""),
                "kernel": "6.6.8-200.fc39.x86_64",
                "origin": "Fedora Project",
                "inventory": "fedora-39",
            },
            {
                "name": "Fedora 38",
                "version": "38",
                "distribution": "Thirty Eight",
                "os_release": ("fedora", "", "38", ""),
                "kernel": "6.6.8-100.fc38.x86_64",
                "origin": "Fedora Project",
                "inventory": "fedora-38",
            },
            {
                "name": "Fedora 37",
                "version": "37",
                "distribution": "Thirty Seven",
                "os_release": ("fedora", "", "37", ""),
                "kernel": "6.5.12-100.fc37.x86_64",
                "origin": "Fedora Project",
                "inventory": "fedora-37",
            },
            {
                "name": "Rocky Linux 8.5",
                "version": "8.5",
                "distribution": "Green Obsidian",
                "os_release": ("rocky", "rhel centos fedora", "8.5", ""),
                "kernel": "4.18.0-348.el8.0.2.x86_64",
                "origin": "Rocky Enterprise Software Foundation",
                "inventory": "rocky-8",
            },
        ],
        "mac": [
            {"name": "macOS Monterey", "version": "12.3", "build": "21E230"},
            {"name": "macOS Big Sur", "version": "11.6.4", "build": "20G230"},
            {"name": "macOS Catalina", "version": "10.15.7", "build": "19H15"},
            {"name": "macOS Mojave", "version": "10.14.6", "build": "18G103"},
            {"name": "macOS High Sierra", "version": "10.13.6", "build": "17G14019"},
        ],
    }

    def set_operating_system(self, template_inventory, os_type, os_details):
        """
        Fill the sections the server reads the platform from, and the package
        origin, for the simulated OS: the inventory files hold placeholders.
        """
        if os_type in ("debian", "rhel"):
            os_id, os_like, version_id, codename = os_details["os_release"]
            # The generated inventories name the kernel their packages hold
            current = (template_inventory.get("OS RELEASE") or [{}])[0]
            kernel = current.get("RUNNING_KERNEL") or os_details["kernel"]
            template_inventory["OS RELEASE"] = [
                {
                    "ID": os_id,
                    "ID_LIKE": os_like,
                    "VERSION_ID": version_id,
                    "CODENAME": codename,
                    "RUNNING_KERNEL": kernel,
                }
            ]
            # Debian family: apt origin; RPM: the vendor, read as origin
            origin_field = "ORIGIN" if os_type == "debian" else "PUBLISHER"
            origin = os_details["origin"]
            if os_type == "debian":
                origin = f" {origin}"
            for package in template_inventory.get("SOFTWARES", []):
                package[origin_field] = origin
        else:
            name = os_details["name"]
            if os_type == "windows":
                name = f"Microsoft {name}"
            template_inventory["OPERATING SYSTEM"] = [
                {"OS NAME": name, "OS VERSION": os_details["version"]}
            ]

    def generate_serial_number(self, os_type):
        """Generate a realistic serial number based on OS type"""
        prefixes = {
            "windows": ["00331", "00426", "00512"],
            "debian": ["LNX", "SRV", "DEB"],
            "rhel": ["LNX", "SRV", "RHEL"],
            "mac": ["C02", "D25", "K02"],
        }
        prefix = random.choice(prefixes[os_type])
        return f"{prefix}-{random.randint(10000, 99999)}-{random.randint(10000, 99999)}"

    def generate_mac_address(self):
        """Generate a realistic MAC address"""
        return ":".join([f"{random.randint(0, 255):02x}" for _ in range(6)])

    def on_start(self):
        # Retrieve auth token at startup
        self.token = Auth.get_token(self)

    # {file path: template inventory}, read once per process
    inventories = {}

    def load_template_inventory(self, file_path):
        """
        Load JSON template inventory file, a copy the caller can change.
        """
        if file_path not in self.inventories:
            try:
                with open(file_path, "r", encoding="utf-8") as file:
                    data = json.load(file)
            except Exception as e:
                print(f"An error occured whend attemps to load json inventory file : {e}")
                return None
            self.inventories[file_path] = data.get("template_inventory", None)
        inventory = self.inventories[file_path]
        return copy.deepcopy(inventory) if inventory is not None else None

    @task(10)
    def post_inventory(self):
        """
        POST /asset/collection
        """
        if self.token:
            # Generate random num between 0001 and 9999
            random_number = f"{random.randint(1, 99999):05}"
            # Random selection of an operating system for osname
            os_type = random.choice(list(self.os_options.keys()))
            os_details = random.choice(self.os_options[os_type])
            unique_uuid = str(uuid.uuid4())
            
            template_map = {"windows": 5, "debian": 2, "rhel": 3, "mac": 4}
            template = template_map[os_type]

            # Linux: the packages of the simulated distribution
            # (tools/build_inventories.py); Windows and macOS: one inventory
            inventory = os_details.get("inventory", os_type)
            if "inventory" in os_details and random.random() < self.UPDATED_SHARE:
                inventory = f"{inventory}-updated"
            file_path = f"files/{inventory}_inventory.json"
            template_inventory = self.load_template_inventory(file_path)

            if not template_inventory:
                print(f"Unable to load 'template_inventory' from JSON file for OS : {os_type}")
                return
            self.set_operating_system(template_inventory, os_type, os_details)

            # Data preparation with dynamic incrementation
            data = {
                "name": f"PC-{os_details['name'].upper()}-{random_number}",
                "description": "System updated with template",
                "serial": f"00000-00000-00000-{random_number}",
                "osname": os_details["name"],
                "osversion": os_details["version"],
                "uuid": unique_uuid,
                "srcip": f"192.168.{random.randint(0, 255)}.{random.randint(1, 254)}",
                "srcmac": self.generate_mac_address(),
                "domain": (
                    random.choice(["WORKGROUP", "ENTERPRISE", "LOCAL"])
                    if os_type == "windows"
                    else random.choice(["WORKGROUP", "CORP", "LOCAL"])
                ),
                "template": template,
                "template_inventory": template_inventory,
            }

            # Sending the POST request with the authentication token
            response = self.client.post(
                "/asset/collection/",
                headers={
                    "Authorization": f"Token {self.token}",
                    "Content-Type": "application/json",
                },
                data=json.dumps(data),
            )

            if response.status_code != 201:
                print(
                    "An error occured when attempt to POST asset collection : ",
                    response.text,
                )

        else:
            print("Token not available, request not executed")

    @task(1)
    def get_asset(self):
        """
        GET /asset/bases
        """
        if self.token:
            response = self.client.get(
                "/asset/bases/", headers={"Authorization": f"Token {self.token}"}
            )

            if response.status_code in (200, 201):
                self.assets = response.json()
                asset_count = (
                    len(self.assets)
                    if isinstance(self.assets, list)
                    else self.assets.get("count", "Assets not available")
                )
                print(f"Number of retrieved assets : {asset_count}")
            else:
                print(
                    "An error occured when attempt to retrieve asset base : ",
                    response.text,
                )
        else:
            print("Token not available, request not executed")

    @task(1)
    def post_asset_log(self):
        """
        POST /asset/logs/
        """
        if not self.assets:
            print("No assets available for post logs")
            return

        if not self.token:
            print("Token not available, request not executed")
            return

        random_assets = random.sample(self.assets, min(10, len(self.assets)))
        asset_ids = [asset["id"] for asset in random_assets]

        for asset_id in asset_ids:
            post_data = [
                {
                    "asset":asset_id,
                    "scope":"CONFIG_UPDATE",
                    "comment":"Template inventory updated successfully."
                },
                {
                    "asset":asset_id,
                    "scope":"INVENTORY_BASE_UPDATE",
                    "comment":"Inventory updated successfully."
                },
                {
                    "asset":asset_id,
                    "scope":"INVENTORY_EXT_UPDATE",
                    "comment":"Local configuration updated."
                }
            ]

            response = self.client.post(
                f"/asset/logs/",
                headers={
                    "Authorization": f"Token {self.token}",
                    "Content-Type": "application/json",
                },
                data=json.dumps(post_data),
            )

            if response.status_code not in (200, 201):
                print(
                    f"An error occured when attempt to post logs for {asset_id} : {response.text}"
                )
