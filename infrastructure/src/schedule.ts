import { CfnOutput, Stack, aws_scheduler as scheduler, aws_stepfunctions as states } from "aws-cdk-lib";
import type { distribution } from "./distribution";
import { role } from "./roles";
import { account, dailyName, region, subnet } from "./settings";
import { task } from "./task";

function launch(validator: ReturnType<typeof task>, definition: string) {
    return {
        Cluster: validator.cluster, TaskDefinition: definition, LaunchType: "FARGATE", PlatformVersion: "LATEST",
        NetworkConfiguration: { AwsvpcConfiguration: {
            Subnets: [subnet], SecurityGroups: [validator.group], AssignPublicIp: "ENABLED"
        } }
    };
}

function validation(validator: ReturnType<typeof task>) {
    return {
        ...launch(validator, validator.definition),
        Overrides: { ContainerOverrides: [{ Name: "validator", Environment: [
            { Name: "SCHEDULED_TIME", "Value.$": "$.time" }, { Name: "CATALOG_MODE", "Value.$": "$.mode" }
        ] }] }
    };
}

function workflow(validator: ReturnType<typeof task>) {
    const operation = {
        Type: "Task", Resource: "arn:aws:states:::ecs:runTask.sync", ResultPath: "$.task",
        Retry: [{ ErrorEquals: ["States.ALL"], IntervalSeconds: 45, MaxAttempts: 1, BackoffRate: 1 }]
    };
    return {
        StartAt: "Select", TimeoutSeconds: 12600,
        States: {
            Select: { Type: "Choice", Choices: [
                { Variable: "$.mode", StringEquals: "verify", Next: "Validate" },
                { Variable: "$.mode", StringEquals: "daily", Next: "Renew" },
                { Variable: "$.mode", StringEquals: "renew", Next: "Renew" }
            ], Default: "InvalidMode" },
            InvalidMode: { Type: "Fail", Error: "InvalidMode" },
            Renew: { ...operation, TimeoutSeconds: 300, Parameters: launch(validator, validator.renewal),
                Catch: [{ ErrorEquals: ["States.ALL"], ResultPath: "$.renewalError", Next: "AfterRenewal" }],
                Next: "AfterRenewal" },
            AfterRenewal: { Type: "Choice", Choices: [
                { Variable: "$.mode", StringEquals: "daily", Next: "Validate" }
            ], Default: "CheckRenewal" },
            Validate: { ...operation, TimeoutSeconds: 5700, Parameters: validation(validator), Next: "CheckRenewal" },
            CheckRenewal: { Type: "Choice", Choices: [
                { Variable: "$.renewalError", IsPresent: true, Next: "RenewalFailed" }
            ], Default: "Finished" },
            RenewalFailed: { Type: "Fail", Error: "RenewalFailed" },
            Finished: { Type: "Succeed" }
        }
    };
}

export function schedule(stack: Stack, delivery: ReturnType<typeof distribution>) {
    const validator = task(stack, delivery);
    const runner = role(stack, "Workflow", "states", [
        { actions: ["ecs:RunTask"], resources: [validator.definition, validator.renewal], conditions: { ArnEquals: { "ecs:cluster": validator.cluster } } },
        { actions: ["ecs:DescribeTasks", "ecs:StopTask"], resources: ["*"] },
        { actions: ["iam:PassRole"], resources: validator.roles, conditions: { StringEquals: { "iam:PassedToService": "ecs-tasks.amazonaws.com" } } },
        { actions: ["events:PutTargets", "events:PutRule", "events:DescribeRule"],
            resources: ["arn:aws:events:" + region + ":" + account + ":rule/StepFunctionsGetEventsForECSTaskRule"] }
    ]);
    const machine = new states.CfnStateMachine(stack, "DailyWorkflow", {
        stateMachineName: dailyName, stateMachineType: "STANDARD", roleArn: runner.attrArn, definition: workflow(validator)
    });
    const trigger = role(stack, "Schedule", "scheduler", [{ actions: ["states:StartExecution"], resources: [machine.ref] }]);
    new scheduler.CfnSchedule(stack, "DailySchedule", {
        name: dailyName, state: "ENABLED", scheduleExpression: "cron(0 20 * * ? *)",
        scheduleExpressionTimezone: "America/Guayaquil", flexibleTimeWindow: { mode: "OFF" },
        target: { arn: machine.ref, roleArn: trigger.attrArn, retryPolicy: { maximumRetryAttempts: 2, maximumEventAgeInSeconds: 1800 },
            input: JSON.stringify({ mode: "daily", time: "<aws.scheduler.scheduled-time>" }) }
    });
    new CfnOutput(stack, "DailyArn", { value: machine.ref });
}
