import { Stack, aws_cloudwatch as cloudwatch, aws_lambda as lambda } from "aws-cdk-lib";
import { account, dailyName, logGroup, region } from "./settings";

const machine = {
    namespace: "AWS/States",
    dimension: { name: "StateMachineArn", value: "arn:aws:states:" + region + ":" + account + ":stateMachine:" + dailyName }
};
const scheduler = { namespace: "AWS/Scheduler", dimension: { name: "ScheduleGroup", value: "default" } };
const hour = 3600;

interface Watch {
    readonly name: string;
    readonly text: readonly string[];
    readonly source: typeof machine;
    readonly metrics: readonly string[];
    readonly operation: "+" | "-";
    readonly condition: Pick<cloudwatch.CfnAlarmProps, "comparisonOperator" | "evaluationPeriods" | "threshold" | "treatMissingData">;
    readonly period: number;
}

const failed: Watch = {
    name: "codelabs-tv-daily-failed", source: machine, period: 300,
    metrics: ["ExecutionsFailed", "ExecutionsTimedOut"], operation: "+",
    text: [
        "El proceso diario de los canales falló",
        "Qué pasó: se detuvo con un error después de reintentar. Los televisores siguen funcionando con la última lista disponible.",
        "Qué hacer: revisa los registros y vuelve a ejecutar el proceso."
    ],
    condition: { comparisonOperator: "GreaterThanThreshold", threshold: 0, evaluationPeriods: 1, treatMissingData: "notBreaching" }
};

const idle: Watch = {
    name: "codelabs-tv-daily-not-started", source: scheduler, period: hour,
    metrics: ["InvocationAttemptCount", "TargetErrorCount"], operation: "-",
    text: [
        "La lista de canales no se actualizó hoy",
        "Qué pasó: el proceso de las 20:00 no arrancó. Los televisores siguen con la última lista publicada.",
        "Qué hacer: revisa que el horario del proceso siga activo y ejecútalo a mano."
    ],
    condition: { comparisonOperator: "LessThanThreshold", threshold: 1, evaluationPeriods: 25, treatMissingData: "breaching" }
};

function alarm(stack: Stack, id: string, watch: Watch, notifier: string) {
    const readings = watch.metrics.map((metricName, index) => ({
        id: "m" + index, returnData: false, metricStat: {
            metric: { namespace: watch.source.namespace, metricName, dimensions: [watch.source.dimension] },
            period: watch.period, stat: "Sum"
        }
    }));
    const total = { id: "total", expression: readings.map(({ id: reading }) => "FILL(" + reading + ",0)").join(watch.operation), returnData: true };
    const watched = new cloudwatch.CfnAlarm(stack, id, {
        ...watch.condition, alarmName: watch.name, metrics: [total, ...readings], alarmActions: [notifier],
        alarmDescription: [...watch.text, "Urgencia: media", "Registros: " + logGroup].join("\n")
    });
    new lambda.CfnPermission(stack, id + "Invocation", {
        action: "lambda:InvokeFunction", functionName: notifier, principal: "lambda.alarms.cloudwatch.amazonaws.com",
        sourceAccount: account, sourceArn: watched.attrArn
    });
}

export function alarms(stack: Stack, notifier: string) {
    alarm(stack, "DailyFailed", failed, notifier);
    alarm(stack, "DailyNotStarted", idle, notifier);
}
