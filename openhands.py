from pathlib import Path
import sys

import pulumi

sys.path.insert(0, str(Path(__file__).resolve().parent))

from src import compute
from src import config
from src import database
from src import dns
from src import loadbalancer
from src import service
from src import storage

pulumi.export("instanceName", config.instance_name)
pulumi.export("clusterName", compute.cluster.name)
pulumi.export("serviceName", service.service.name)
pulumi.export("efsId", storage.filesystem.id)
pulumi.export("rdsEndpoint", database.instance.endpoint)
pulumi.export("image", f"{compute.config.image_repository}:{compute.config.image_tag}")
pulumi.export("databaseIdentifier", database.instance.identifier)

if config.enable_ingress:
    pulumi.export("albDnsName", loadbalancer.load_balancer.dns_name)
    pulumi.export("dnsRecord", dns.record.fqdn)
    pulumi.export("targetGroupArn", loadbalancer.target_group.arn)
