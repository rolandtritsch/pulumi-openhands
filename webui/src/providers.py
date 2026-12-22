import pulumi_aws as aws

# CloudFront (and ACM certificates attached to a CloudFront distribution)
# only ever accept a certificate issued in us-east-1, regardless of which
# region the rest of this stack -- or the sibling pulumi-openhands backend
# stacks -- run in (eu-west-1). This provider exists solely to issue that
# one certificate there; every other resource in this stack uses the
# default provider (aws:region config, same as the backend stacks).
us_east_1 = aws.Provider("webui-us-east-1", region="us-east-1")
