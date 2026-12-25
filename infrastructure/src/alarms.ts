import { Stack, aws_cloudwatch as cloudwatch, aws_lambda as lambda } from "aws-cdk-lib";
import { account, dailyName, logGroup, region } from "./settings";

const machine = {
    namespace: "AWS/States",
    dimension: { name: "StateMachineArn", value: "arn:aws:states:" + region + ":" + account + ":stateMachine:" + dailyName }
};
const scheduler = { namespace: "AWS/Scheduler", dimension: { name: "ScheduleGroup", value: "default" } };
const catalog = { namespace: "CodelabsTV", dimension: { name: "Mode", value: "daily" } };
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
        "El proceso diario de Codelabs TV terminó con un error",
        "Qué pasó: falló un paso después de reintentar. Si fue Validate, los televisores siguen con la última lista publicada. Si fue RenewalFailed, la lista sí se publicó y solo falló la renovación del acceso de los televisores.",
        "Qué hacer: abre la ejecución fallida de codelabs-tv-daily en Step Functions para ver el paso, revisa los registros y usa Nueva ejecución sin cambiar la entrada, que conserva la hora original."
    ],
    condition: { comparisonOperator: "GreaterThanThreshold", threshold: 0, evaluationPeriods: 1, treatMissingData: "notBreaching" }
};

const idle: Watch = {
    name: "codelabs-tv-daily-not-started", source: scheduler, period: hour,
    metrics: ["InvocationAttemptCount", "TargetErrorCount"], operation: "-",
    text: [
        "La lista de canales no se actualizó hoy",
        "Qué pasó: el proceso de las 20:00 no arrancó. Los televisores siguen con la última lista publicada.",
        "Qué hacer: revisa que el horario siga activo y ejecuta codelabs-tv-daily en Step Functions con el modo daily y la hora prevista de ese día, las 20:00 de Ecuador. Con una hora anterior a las 20:00 falla. El ADR 006 tiene la entrada."
    ],
    condition: { comparisonOperator: "LessThanThreshold", threshold: 1, evaluationPeriods: 25, treatMissingData: "breaching" }
};

const stale: Watch = {
    name: "codelabs-tv-daily-stale", source: catalog, period: 300,
    metrics: ["StaleCatalog"], operation: "+",
    text: [
        "La lista de canales lleva al menos dos días sin renovarse",
        "Qué pasó: el proceso terminó, pero retuvo la lista nueva porque perdía demasiados canales o le faltaban datos. Los televisores siguen con la última lista publicada.",
        "Qué hacer: revisa si IPTV-org perdió canales. Si se recuperan, la lista se renueva sola. Si la pérdida es definitiva y supera la mitad, hay que ajustar el límite en el proceso y en la aplicación."
    ],
    condition: { comparisonOperator: "GreaterThanThreshold", threshold: 0, evaluationPeriods: 1, treatMissingData: "notBreaching" }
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
    alarm(stack, "DailyStale", stale, notifier);
}
