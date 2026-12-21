import { CfnParameter, RemovalPolicy, Stack, aws_ecs as ecs, aws_logs as logs } from "aws-cdk-lib";
import { role } from "./roles";
import { bucket, clusterName, database, logGroup, region, registry, repositoryArn } from "./settings";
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
        mountPoints: [{ sourceVolume: "history", containerPath: database }],
        logConfiguration: { logDriver: "awslogs", options: {
            "awslogs-group": logGroup, "awslogs-region": region, "awslogs-stream-prefix": "daily"
        } }
    };
}

export function task(stack: Stack) {
    const cluster = new ecs.CfnCluster(stack, "Cluster", { clusterName });
    const volume = storage(stack);
    const runner = execution(stack);
    const worker = role(stack, "Task", "ecs-tasks", [
        { actions: ["elasticfilesystem:ClientMount", "elasticfilesystem:ClientWrite"], resources: [volume.filesystem.attrArn],
            conditions: { StringEquals: { "elasticfilesystem:AccessPointArn": volume.access.attrArn } } },
        { actions: ["s3:GetObject", "s3:PutObject"], resources: ["daily", "verify"].map(mode =>
            "arn:aws:s3:::" + bucket + "/catalog/" + mode + "/liquid-*") }
    ]);
    const definition = new ecs.CfnTaskDefinition(stack, "Validator", {
        family: registry, cpu: "1024", memory: "2048", requiresCompatibilities: ["FARGATE"], networkMode: "awsvpc",
        runtimePlatform: { cpuArchitecture: "ARM64", operatingSystemFamily: "LINUX" },
        taskRoleArn: worker.attrArn, executionRoleArn: runner.attrArn,
        volumes: [{ name: "history", efsVolumeConfiguration: { filesystemId: volume.filesystem.ref,
            authorizationConfig: { accessPointId: volume.access.ref, iam: "ENABLED" }, transitEncryption: "ENABLED" } }],
        containerDefinitions: [container(stack)]
    });
    definition.addResourceDependency(volume.mount);
    return { cluster: cluster.attrArn, definition: definition.ref, roles: [runner.attrArn, worker.attrArn],
        group: volume.taskGroup.attrGroupId };
}
