from pathlib import Path
import sys

import pulumi

sys.path.insert(0, str(Path(__file__).resolve().parent))

from src import cdn
from src import config
from src import dns
from src import storage

pulumi.export("hostname", config.hostname)
pulumi.export("bucketName", storage.bucket.id)
pulumi.export("distributionId", cdn.distribution.id)
pulumi.export("distributionDomainName", cdn.distribution.domain_name)
pulumi.export("dnsRecord", dns.record.fqdn)
