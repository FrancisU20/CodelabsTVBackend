import { CfnParameter, RemovalPolicy, Stack, aws_ecs as ecs, aws_logs as logs } from "aws-cdk-lib";
import { role } from "./roles";
import type { distribution } from "./distribution";
import { account, bucket, clusterName, database, logGroup, region, registry, repositoryArn } from "./settings";
import { storage } from "./storage";

function execution(stack: Stack) {
    const group = new logs.CfnLogGroup(stack, "ValidationLogs", { logGroupName: logGroup, retentionInDays: 14 });
    group.applyRemovalPolicy(RemovalPolicy.RETAIN);
    return role(stack, "TaskExecution", "ecs-tasks", [
        { actions: ["ecr:GetAuthorizationToken"], resources: ["*"] },
        { actions: ["ecr:GetDownloadUrlForLayer", "ecr:BatchGetImage", "ecr:BatchCheckLayerAvailability"], resources: [repositoryArn] },
        { actions: ["logs:CreateLogStream", "logs:PutLogEvents"], resources: [group.attrArn] }
    ]);
}

function container(stack: Stack) {
    const image = new CfnParameter(stack, "ContainerImage", {
        type: "String", allowedPattern: "042906007584[.]dkr[.]ecr[.]us-east-1[.]amazonaws[.]com/codelabs-tv-validator@sha256:[a-f0-9]{64}"
    });
    return {
        name: "validator", image: image.valueAsString, essential: true, user: "10001:10001",
        readonlyRootFilesystem: true, linuxParameters: { capabilities: { drop: ["ALL"] } },
        environment: [{ name: "CATALOG_BUCKET", value: bucket }],
        logConfiguration: { logDriver: "awslogs", options: {
            "awslogs-group": logGroup, "awslogs-region": region, "awslogs-stream-prefix": "daily"
        } }
    };
}

function signingRole(stack: Stack) {
    const storageArn = "arn:aws:s3:::" + bucket;
    return role(stack, "TaskRenewal", "ecs-tasks", [
        { actions: ["ssm:GetParameter"], resources: [
            "arn:aws:ssm:" + region + ":" + account + ":parameter/codelabs/tv/signing/private"
        ] },
        { actions: ["s3:GetObject"], resources: [storageArn + "/private/devices.json"] },
        { actions: ["s3:GetObject", "s3:PutObject"], resources: [storageArn + "/catalog/daily/renewals/*.bin"] }
    ]);
}

function platform(executionRoleArn: string) {
    return {
        requiresCompatibilities: ["FARGATE"], networkMode: "awsvpc", executionRoleArn,
        runtimePlatform: { cpuArchitecture: "ARM64", operatingSystemFamily: "LINUX" }
    };
}

function signer(image: ReturnType<typeof container>, delivery: ReturnType<typeof distribution>) {
    return {
        ...image, name: "renewal", entryPoint: ["python", "renewal.py"],
        environment: [...image.environment, { name: "CATALOG_DOMAIN", value: delivery.domain },
            { name: "READER_KEY_ID", value: delivery.keyId }]
    };
}

export function task(stack: Stack, delivery: ReturnType<typeof distribution>) {
    const cluster = new ecs.CfnCluster(stack, "Cluster", { clusterName });
    const volume = storage(stack);
    const runner = execution(stack);
    const worker = role(stack, "Task", "ecs-tasks", [
        { actions: ["elasticfilesystem:ClientMount", "elasticfilesystem:ClientWrite"], resources: [volume.filesystem.attrArn],
            conditions: { StringEquals: { "elasticfilesystem:AccessPointArn": volume.access.attrArn } } },
        { actions: ["s3:GetObject", "s3:PutObject"], resources: ["daily", "verify"].map(mode =>
            "arn:aws:s3:::" + bucket + "/catalog/" + mode + "/liquid-*") }
    ]);
    const image = container(stack);
    const signing = signingRole(stack);
    const renewal = new ecs.CfnTaskDefinition(stack, "Renewal", {
        ...platform(runner.attrArn), family: registry + "-renewal", cpu: "256", memory: "512",
        taskRoleArn: signing.attrArn, containerDefinitions: [signer(image, delivery)]
    });
    const definition = new ecs.CfnTaskDefinition(stack, "Validator", {
        ...platform(runner.attrArn), family: registry, cpu: "1024", memory: "2048", taskRoleArn: worker.attrArn,
        volumes: [{ name: "history", efsVolumeConfiguration: { filesystemId: volume.filesystem.ref,
            authorizationConfig: { accessPointId: volume.access.ref, iam: "ENABLED" }, transitEncryption: "ENABLED" } }],
        containerDefinitions: [{ ...image, mountPoints: [{ sourceVolume: "history", containerPath: database }] }]
    });
    definition.addResourceDependency(volume.mount);
    return { cluster: cluster.attrArn, definition: definition.ref, renewal: renewal.ref,
        roles: [runner.attrArn, worker.attrArn, signing.attrArn],
        group: volume.taskGroup.attrGroupId };
}
