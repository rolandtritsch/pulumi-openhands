import pulumi_aws as aws

from . import config

# Private bucket: no website hosting, no public bucket policy. CloudFront
# reaches it via Origin Access Control (see cdn.py), which is the only
# principal the bucket policy (also in cdn.py, since it needs the
# distribution's ARN) ever grants access to.
bucket = aws.s3.BucketV2(
    "webui-bucket",
    tags={"Name": f"{config.hostname}-webui"},
)

public_access_block = aws.s3.BucketPublicAccessBlock(
    "webui-bucket-public-access-block",
    bucket=bucket.id,
    block_public_acls=True,
    block_public_policy=True,
    ignore_public_acls=True,
    restrict_public_buckets=True,
)

encryption = aws.s3.BucketServerSideEncryptionConfigurationV2(
    "webui-bucket-encryption",
    bucket=bucket.id,
    rules=[{"apply_server_side_encryption_by_default": {"sse_algorithm": "AES256"}}],
)
