import pulumi_aws as aws
import pulumi_random as random

from . import config
from . import database

_PREFIX = config.instance_name

local_backend_api_key = random.RandomPassword(
    "openhands-local-backend-api-key",
    length=32,
    special=False,
)

database_url_secret = aws.secretsmanager.Secret(
    "openhands-automation-db-url-secret", name=f"{_PREFIX}/automation-db-url"
)
database_url_secret_version = aws.secretsmanager.SecretVersion(
    "openhands-automation-db-url-secret-version",
    secret_id=database_url_secret.id,
    secret_string=database.database_url,
)

local_backend_api_key_secret = aws.secretsmanager.Secret(
    "openhands-local-backend-api-key-secret", name=f"{_PREFIX}/local-backend-api-key"
)
local_backend_api_key_secret_version = aws.secretsmanager.SecretVersion(
    "openhands-local-backend-api-key-secret-version",
    secret_id=local_backend_api_key_secret.id,
    secret_string=local_backend_api_key.result,
)
