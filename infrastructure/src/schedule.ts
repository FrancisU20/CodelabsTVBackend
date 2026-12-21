import { CfnOutput, Stack, aws_scheduler as scheduler, aws_stepfunctions as states } from "aws-cdk-lib";
import { role } from "./roles";
import { account, dailyName, region, subnet } from "./settings";
import { task } from "./task";

function workflow(validator: ReturnType<typeof task>) {
    return {
        StartAt: "Validate", TimeoutSeconds: 12000,
        States: {
            Validate: {
                Type: "Task", Resource: "arn:aws:states:::ecs:runTask.sync", TimeoutSeconds: 5700,
                Parameters: {
                    Cluster: validator.cluster, TaskDefinition: validator.definition, LaunchType: "FARGATE", PlatformVersion: "LATEST",
                    NetworkConfiguration: { AwsvpcConfiguration: {
                        Subnets: [subnet], SecurityGroups: [validator.group], AssignPublicIp: "ENABLED"
                    } },
                    Overrides: { ContainerOverrides: [{ Name: "validator", Environment: [
                        { Name: "SCHEDULED_TIME", "Value.$": "$.time" }, { Name: "CATALOG_MODE", "Value.$": "$.mode" }
                    ] }] }
                },
                Retry: [{ ErrorEquals: ["States.ALL"], IntervalSeconds: 45, MaxAttempts: 1, BackoffRate: 1 }],
                End: true
            }
        }
    };
}

export function schedule(stack: Stack) {
    const validator = task(stack);
    const runner = role(stack, "Workflow", "states", [
        { actions: ["ecs:RunTask"], resources: [validator.definition], conditions: { ArnEquals: { "ecs:cluster": validator.cluster } } },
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
        name: dailyName, state: "ENABLED", scheduleExpression: "cron(0 19 * * ? *)",
        scheduleExpressionTimezone: "America/Guayaquil", flexibleTimeWindow: { mode: "OFF" },
        target: { arn: machine.ref, roleArn: trigger.attrArn, retryPolicy: { maximumRetryAttempts: 2, maximumEventAgeInSeconds: 1800 },
            input: JSON.stringify({ mode: "daily", time: "<aws.scheduler.scheduled-time>" }) }
    });
    new CfnOutput(stack, "DailyArn", { value: machine.ref });
}
