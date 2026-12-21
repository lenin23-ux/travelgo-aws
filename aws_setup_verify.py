"""TravelGo AWS — Environment, IAM Role, DynamoDB Schema & SNS Verifier.

Run this script on your EC2 instance (with IAM Role TravelGoEC2Role attached)
before starting app.py:

    python aws_setup_verify.py
"""

from pathlib import Path
import os
import re
import sys

import boto3
from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError
from dotenv import load_dotenv

load_dotenv()

AWS_REGION = os.environ.get("AWS_REGION", "us-east-1").strip()
USERS_TABLE = os.environ.get("USERS_TABLE", "Users").strip()
BOOKINGS_TABLE = os.environ.get("BOOKINGS_TABLE", "Bookings").strip()
SNS_TOPIC_ARN = os.environ.get("SNS_TOPIC_ARN", "").strip()

EXPECTED_SCHEMAS = {
    USERS_TABLE: ("Email", "S"),
    BOOKINGS_TABLE: ("Booking ID", "S"),
}

# Patterns indicating forbidden hardcoded credentials in source code
CREDENTIAL_PATTERNS = [
    re.compile(r"aws_access_key_id\s*=", re.IGNORECASE),
    re.compile(r"aws_secret_access_key\s*=", re.IGNORECASE),
    re.compile(r"aws_session_token\s*=", re.IGNORECASE),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"ASIA[0-9A-Z]{16}"),
]

SKIP_DIRS = {"venv", ".venv", "__pycache__", ".git", ".antigravity"}
SKIP_FILES = {"RULES.md", "aws_setup_verify.py"}


def check_no_hardcoded_credentials() -> bool:
    print("\n[1/4] Scanning project files for hardcoded AWS credentials...")
    root = Path(__file__).resolve().parent
    findings = []

    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if path.name in SKIP_FILES:
            continue
        if path.suffix.lower() not in {".py", ".html", ".js", ".css", ".env", ".txt", ".md"}:
            continue
        try:
            content = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for lineno, line in enumerate(content.splitlines(), start=1):
            for pat in CREDENTIAL_PATTERNS:
                if pat.search(line):
                    findings.append(f"  - {path.relative_to(root)}:{lineno}: matched {pat.pattern}")

    if findings:
        print("  FAIL: Potential hardcoded credentials detected:")
        for item in findings:
            print(item)
        return False

    print("  PASS: No hardcoded AWS credentials found.")
    return True


def check_iam_identity() -> bool:
    print("\n[2/4] Checking AWS caller identity (expecting EC2 IAM Role TravelGoEC2Role)...")
    for env_key in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
        if os.environ.get(env_key):
            print(f"  WARN: Environment variable {env_key} is set. On EC2, rely on TravelGoEC2Role instead.")

    try:
        sts = boto3.client("sts", region_name=AWS_REGION)
        identity = sts.get_caller_identity()
        arn = identity.get("Arn", "")
        print(f"  PASS: Account={identity.get('Account')} | ARN={arn}")
        if "TravelGoEC2Role" not in arn:
            print("  WARN: Caller ARN does not reference TravelGoEC2Role (okay if testing locally).")
        return True
    except NoCredentialsError:
        print("  FAIL: No AWS credentials available. Attach IAM Role TravelGoEC2Role to EC2.")
        return False
    except (ClientError, BotoCoreError) as exc:
        print(f"  FAIL: STS identity check failed: {exc}")
        return False


def check_dynamodb_tables() -> bool:
    print(f"\n[3/4] Verifying DynamoDB tables in region {AWS_REGION}...")
    client = boto3.client("dynamodb", region_name=AWS_REGION)
    all_ok = True

    for table_name, (expected_pk, expected_type) in EXPECTED_SCHEMAS.items():
        try:
            desc = client.describe_table(TableName=table_name)["Table"]
            key_schema = desc.get("KeySchema", [])
            attr_defs = {a["AttributeName"]: a["AttributeType"] for a in desc.get("AttributeDefinitions", [])}
            hash_keys = [k["AttributeName"] for k in key_schema if k["KeyType"] == "HASH"]

            if hash_keys != [expected_pk]:
                print(
                    f"  FAIL: Table '{table_name}' partition key is {hash_keys!r}, "
                    f"expected [{expected_pk!r}] (case & space sensitive)."
                )
                all_ok = False
                continue

            actual_type = attr_defs.get(expected_pk)
            if actual_type != expected_type:
                print(
                    f"  FAIL: Table '{table_name}' key '{expected_pk}' has type '{actual_type}', "
                    f"expected '{expected_type}'."
                )
                all_ok = False
                continue

            status = desc.get("TableStatus", "UNKNOWN")
            print(f"  PASS: Table '{table_name}' ({status}) — Partition Key: '{expected_pk}' ({actual_type})")
        except ClientError as exc:
            print(f"  FAIL: Table '{table_name}' check failed: {exc.response['Error']['Message']}")
            all_ok = False
        except BotoCoreError as exc:
            print(f"  FAIL: Table '{table_name}' check failed: {exc}")
            all_ok = False

    return all_ok


def check_sns_topic() -> bool:
    print(f"\n[4/4] Verifying Amazon SNS topic...")
    if not SNS_TOPIC_ARN:
        print("  WARN: SNS_TOPIC_ARN is not set in environment / .env.")
        return False

    try:
        sns = boto3.client("sns", region_name=AWS_REGION)
        attrs = sns.get_topic_attributes(TopicArn=SNS_TOPIC_ARN)["Attributes"]
        confirmed = int(attrs.get("SubscriptionsConfirmed", 0))
        pending = int(attrs.get("SubscriptionsPending", 0))
        print(f"  PASS: Topic reachable — ARN={SNS_TOPIC_ARN}")
        print(f"        Subscriptions: confirmed={confirmed}, pending={pending}")
        if confirmed == 0:
            print("  WARN: No confirmed email subscriptions yet. Confirm your SNS subscription email!")
        return True
    except (ClientError, BotoCoreError) as exc:
        print(f"  FAIL: SNS topic verification failed: {exc}")
        return False


def main() -> int:
    print("=" * 64)
    print("  TravelGo AWS — Course Regulation & Setup Verifier")
    print("=" * 64)
    results = [
        check_no_hardcoded_credentials(),
        check_iam_identity(),
        check_dynamodb_tables(),
        check_sns_topic(),
    ]
    print("\n" + "=" * 64)
    if all(results):
        print("  ALL CHECKS PASSED — Ready to run: python app.py")
        print("=" * 64)
        return 0
    print("  ONE OR MORE CHECKS FAILED — Review messages above.")
    print("=" * 64)
    return 1


if __name__ == "__main__":
    sys.exit(main())
