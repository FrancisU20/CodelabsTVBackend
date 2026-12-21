const assert = require("node:assert/strict");
const test = require("node:test");
const { Resources: resources } = require("../cdk.out/CodelabsTvCatalog.template.json");
const { Properties: schedule } = resources.DailySchedule;

test("schedule_daily_preservesEcuadorWallTimeAndOriginalEvent", () => {
    assert.equal(schedule.ScheduleExpressionTimezone, "America/Guayaquil");
    assert.equal(schedule.ScheduleExpression, "cron(0 19 * * ? *)");
    assert.equal(schedule.FlexibleTimeWindow.Mode, "OFF");
    assert.deepEqual(JSON.parse(schedule.Target.Input), { mode: "daily", time: "<aws.scheduler.scheduled-time>" });
});

test("delivery_anonymous_requiresSignatureAndBlocksPublicBucket", () => {
    const behavior = resources.Delivery.Properties.DistributionConfig.DefaultCacheBehavior;
    assert.deepEqual(behavior.TrustedKeyGroups, [{ Ref: "ReaderGroup" }]);
    assert.equal(behavior.ViewerProtocolPolicy, "https-only");
    assert.ok(Object.values(resources.Catalog.Properties.PublicAccessBlockConfiguration).every(Boolean));
});

test("compute_scheduledTask_usesArmAndEncryptedPrivateVolume", () => {
    const task = resources.Validator.Properties;
    assert.equal(task.RuntimePlatform.CpuArchitecture, "ARM64");
    assert.equal(task.Volumes[0].EFSVolumeConfiguration.TransitEncryption, "ENABLED");
    assert.equal(task.Volumes[0].EFSVolumeConfiguration.AuthorizationConfig.IAM, "ENABLED");
    assert.equal(resources.ValidatorNetwork.Properties.SecurityGroupIngress, undefined);
    assert.equal(resources.DailyWorkflow.Properties.Definition.States.Validate.Resource, "arn:aws:states:::ecs:runTask.sync");
});

test("budget_production_notifiesOnThreeDollars", () => {
    const budget = resources.MonthlyBudget.Properties;
    assert.deepEqual(budget.Budget.BudgetLimit, { Amount: 3, Unit: "USD" });
    assert.equal(budget.Budget.TimeUnit, "MONTHLY");
    assert.equal(budget.NotificationsWithSubscribers[0].Notification.Threshold, 100);
});
