#!/usr/bin/env bash
# One-time AWS setup for staging, run by a person with administrator access in AWS CloudShell
# (AWS console, top bar, CloudShell icon; region Asia Pacific (Mumbai) ap-south-1):
#
#   curl -fsSL https://raw.githubusercontent.com/luvkesh/Marketing/main/infra/scripts/bootstrap-cloudshell.sh | bash
#
# Applies infra/terraform/bootstrap: a private Terraform state bucket, GitHub's OIDC provider,
# and the two roles GitHub Actions takes (deploy, infrastructure). No AWS keys are created.
# Prints the values to add to the repository's GitHub environments. Safe to run again.
set -euo pipefail

TF_VERSION=1.17.3
REPO=https://github.com/luvkesh/Marketing.git
REGION=${AWS_REGION:-ap-south-1}
WORK=$HOME/mos-bootstrap

account=$(aws sts get-caller-identity --query Account --output text)
bucket="mos-staging-tfstate-$account"
echo "AWS account $account, region $REGION, state bucket $bucket"

mkdir -p "$WORK/bin"
if ! "$WORK/bin/terraform" version 2>/dev/null | grep -q "v$TF_VERSION"; then
  curl -fsSLo "$WORK/terraform.zip" \
    "https://releases.hashicorp.com/terraform/${TF_VERSION}/terraform_${TF_VERSION}_linux_amd64.zip"
  unzip -oq "$WORK/terraform.zip" -d "$WORK/bin"
  rm "$WORK/terraform.zip"
fi
export PATH="$WORK/bin:$PATH"

if [ -d "$WORK/repo/.git" ]; then
  git -C "$WORK/repo" pull --ff-only -q
else
  git clone -q --depth 1 "$REPO" "$WORK/repo"
fi

# The bootstrap's own state stays in CloudShell's home folder ($WORK/state), which CloudShell
# keeps between sessions. Keep it: running this again then changes nothing.
mkdir -p "$WORK/state"
cd "$WORK/repo/infra/terraform/bootstrap"
terraform init -input=false
terraform apply -input=false -auto-approve -state="$WORK/state/bootstrap.tfstate" \
  -var "state_bucket=$bucket" -var "region=$REGION"

out() { terraform output -state="$WORK/state/bootstrap.tfstate" -raw "$1"; }
cat <<EOF

Done. In GitHub: repository Settings > Environments.

1. Environment "staging-infra" (add yourself as a required reviewer), variables:
     AWS_INFRA_ROLE_ARN = $(out infra_role_arn)
     TF_STATE_BUCKET    = $(out state_bucket)
2. Environment "staging", variable:
     AWS_DEPLOY_ROLE_ARN = $(out deploy_role_arn)
EOF
