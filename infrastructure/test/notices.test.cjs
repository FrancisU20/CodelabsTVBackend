const assert = require("node:assert/strict");
const test = require("node:test");
const { Resources: resources } = require("../cdk.out/CodelabsTvCatalog.template.json");
const notifier = { "Fn::GetAtt": ["NotifierFunction", "Arn"] };
const metricNames = alarm => alarm.Metrics.flatMap(({ MetricStat: reading }) => reading ? [reading.Metric.MetricName] : []);

test("alarm_dailyFailure_watchesErrorsAndTimeouts", () => {
    const alarm = resources.DailyFailed.Properties;
    assert.deepEqual(metricNames(alarm), ["ExecutionsFailed", "ExecutionsTimedOut"]);
    assert.equal(alarm.TreatMissingData, "notBreaching");
});

test("alarm_dailyNotStarted_toleratesOneHourPastTheSchedule", () => {
    const alarm = resources.DailyNotStarted.Properties;
    assert.deepEqual(metricNames(alarm), ["InvocationAttemptCount", "TargetErrorCount"]);
    assert.equal(alarm.Metrics[0].Expression, "FILL(m0,0)-FILL(m1,0)");
    assert.equal(alarm.EvaluationPeriods, 25);
    assert.equal(alarm.Metrics[1].MetricStat.Period, 3600);
    assert.equal(alarm.TreatMissingData, "breaching");
});

test("alarm_dailyStale_watchesTheMetricLoggedByTheJob", () => {
    const { Metrics: [, { MetricStat: reading }], TreatMissingData: missing } = resources.DailyStale.Properties;
    assert.deepEqual(reading.Metric, {
        Namespace: "CodelabsTV", MetricName: "StaleCatalog", Dimensions: [{ Name: "Mode", Value: "daily" }]
    });
    assert.equal(missing, "notBreaching");
});

test("alarm_each_canInvokeTheNotifierWithACompleteDescription", () => {
    ["DailyFailed", "DailyNotStarted", "DailyStale"].forEach(id => {
        assert.deepEqual(resources[id].Properties.AlarmActions, [notifier]);
        assert.deepEqual(resources[id + "Invocation"].Properties.SourceArn, { "Fn::GetAtt": [id, "Arn"] });
        assert.match(resources[id].Properties.AlarmDescription, /^.+\nQué pasó: .+\nQué hacer: .+\nUrgencia: media\nRegistros: \/codelabs\/tv\/validator$/);
    });
});
