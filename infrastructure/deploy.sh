set -euo pipefail
account=042906007584
test "$(aws sts get-caller-identity --query Account --output text)" = "$account"
test "$AWS_REGION" = us-east-1
test "$GITHUB_REF" = refs/heads/master
test "$GITHUB_REPOSITORY" = FrancisU20/CodelabsTVBackend
registry="$account.dkr.ecr.$AWS_REGION.amazonaws.com"
repository=codelabs-tv-validator
image="$registry/$repository"
root=/codelabs/tv/signing
umask 077
scratch=$(mktemp -d)
export DOCKER_CONFIG="$scratch/docker"
trap 'rm -rf -- "$scratch"' EXIT

deploy_stack() {
    local stack="$1"
    shift
    local state
    state=$(aws cloudformation describe-stacks --stack-name "$stack" --query 'Stacks[0].StackStatus' --output text 2>"$scratch/status") || {
        grep -q 'does not exist' "$scratch/status" || { cat "$scratch/status" >&2; return 1; }
        state=NEW
    }
    local recovery=()
    case "$state" in
        NEW|CREATE_FAILED|UPDATE_FAILED) recovery=(--disable-rollback) ;;
    esac
    aws cloudformation deploy --stack-name "$stack" --template-file "infrastructure/cdk.out/$stack.template.json" \
        --capabilities CAPABILITY_NAMED_IAM --no-fail-on-empty-changeset "${recovery[@]}" "$@" || {
        aws cloudformation describe-stack-events --stack-name "$stack" --query "StackEvents[?contains(ResourceStatus, 'FAILED')].[LogicalResourceId,ResourceStatusReason]"
        return 1
    }
}

ensure_signer() {
    if aws ssm get-parameter --name "$root/public" --query Parameter.Value --output text > "$scratch/public.pem" 2>"$scratch/status"; then
        return
    fi
    grep -q ParameterNotFound "$scratch/status" || { cat "$scratch/status" >&2; return 1; }
    openssl genrsa -out "$scratch/private.pem" 2048
    openssl rsa -in "$scratch/private.pem" -pubout -out "$scratch/public.pem"
    aws ssm put-parameter --name "$root/private" --type SecureString --no-overwrite --value "file://$scratch/private.pem"
    aws ssm put-parameter --name "$root/public" --type String --no-overwrite --value "file://$scratch/public.pem"
}

image_digest() {
    aws ecr describe-images --repository-name "$repository" --image-ids imageTag="$GITHUB_SHA" --query 'imageDetails[0].imageDigest' --output text
}

deploy_stack CodelabsTvRegistry
if ! digest=$(image_digest 2>"$scratch/status"); then
    grep -q ImageNotFoundException "$scratch/status" || { cat "$scratch/status" >&2; exit 1; }
    aws ecr get-login-password | docker login --username AWS --password-stdin "$registry"
    docker build --platform linux/arm64 --provenance=false --tag "$image:$GITHUB_SHA" .
    docker push "$image:$GITHUB_SHA"
    digest=$(image_digest)
fi
ensure_signer
notifier="deployments/alarm-notifier-$GITHUB_SHA.zip"
(cd tools/alarm-notices && zip -q -X "$scratch/notifier.zip" ./*.py ./*.html -x './test_*')
aws s3 cp --only-show-errors "$scratch/notifier.zip" "s3://codelabs-tv-$account/$notifier"
deploy_stack CodelabsTvCatalog --parameter-overrides "ContainerImage=$image@$digest" "NotifierCode=$notifier" "PublicKey=$(cat "$scratch/public.pem")"$'\n'
