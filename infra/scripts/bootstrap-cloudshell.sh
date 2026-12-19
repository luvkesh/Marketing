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
REF=${MOS_REF:-main}  # branch to apply the bootstrap from
REGION=${AWS_REGION:-ap-south-1}
# CloudShell keeps only 1 GB in the home folder, and the AWS provider alone is larger, so
# Terraform, the repository and the providers live in /tmp (wiped when the session ends).
# Only the small bootstrap state stays in the home folder.
WORK=/tmp/mos-bootstrap
STATE=$HOME/mos-bootstrap-state
export TF_DATA_DIR=$WORK/tfdata

account=$(aws sts get-caller-identity --query Account --output text)
bucket="mos-staging-tfstate-$account"
echo "AWS account $account, region $REGION, state bucket $bucket"

# An earlier version of this script worked in the home folder: free that space, keep its state.
if [ -d "$HOME/mos-bootstrap" ]; then
  mkdir -p "$STATE"
  [ -f "$HOME/mos-bootstrap/state/bootstrap.tfstate" ] && [ ! -f "$STATE/bootstrap.tfstate" ] &&
    cp "$HOME/mos-bootstrap/state/bootstrap.tfstate" "$STATE/"
  rm -rf "$HOME/mos-bootstrap"
fi
echo "Free space: home $(df -h "$HOME" | awk 'NR==2{print $4}'), /tmp $(df -h /tmp | awk 'NR==2{print $4}')"

mkdir -p "$WORK/bin"
if ! "$WORK/bin/terraform" version 2>/dev/null | grep -q "v$TF_VERSION"; then
  curl -fsSLo "$WORK/terraform.zip" \
    "https://releases.hashicorp.com/terraform/${TF_VERSION}/terraform_${TF_VERSION}_linux_amd64.zip"
  unzip -oq "$WORK/terraform.zip" -d "$WORK/bin"
  rm "$WORK/terraform.zip"
fi
export PATH="$WORK/bin:$PATH"

rm -rf "$WORK/repo"
git clone -q --depth 1 --branch "$REF" "$REPO" "$WORK/repo"

# The bootstrap's own state stays in CloudShell's home folder ($STATE), which CloudShell
# keeps between sessions. Keep it: running this again then changes nothing.
mkdir -p "$STATE"
cd "$WORK/repo/infra/terraform/bootstrap"
terraform init -input=false
terraform apply -input=false -auto-approve -state="$STATE/bootstrap.tfstate" \
  -var "state_bucket=$bucket" -var "region=$REGION"

out() { terraform output -state="$STATE/bootstrap.tfstate" -raw "$1"; }
cat <<EOF

Done. In GitHub: repository Settings > Environments.

1. Environment "staging-infra" (add yourself as a required reviewer), variables:
     AWS_INFRA_ROLE_ARN = $(out infra_role_arn)
     TF_STATE_BUCKET    = $(out state_bucket)
2. Environment "staging", variable:
     AWS_DEPLOY_ROLE_ARN = $(out deploy_role_arn)
EOF
