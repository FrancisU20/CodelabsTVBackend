const assert = require("node:assert/strict");
const test = require("node:test");
const { Resources: resources, Outputs: outputs } = require("../cdk.out/CodelabsTvCatalog.template.json");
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
    const alerts = budget.NotificationsWithSubscribers;
    assert.deepEqual(alerts.map(({ Notification: alert }) => [alert.NotificationType, alert.Threshold]), [["ACTUAL", 80], ["FORECASTED", 100]]);
    assert.ok(alerts.every(({ Subscribers: [only] }) => only.SubscriptionType === "SNS" && only.Address.Ref === "BudgetNotices"));
});

test("renewal_isolatedSigner_excludesHistoryAndValidatorCredentials", () => {
    const renewal = resources.Renewal.Properties;
    const environment = renewal.ContainerDefinitions[0].Environment;
    assert.deepEqual(environment.find(entry => entry.Name === "CATALOG_DOMAIN").Value, outputs.CatalogDomain.Value);
    assert.deepEqual(environment.find(entry => entry.Name === "READER_KEY_ID").Value, outputs.ReaderKeyId.Value);
    assert.equal(renewal.Volumes, undefined);
    assert.deepEqual(renewal.ContainerDefinitions[0].EntryPoint, ["python", "renewal.py"]);
    assert.deepEqual(renewal.TaskRoleArn, { "Fn::GetAtt": ["TaskRenewal", "Arn"] });
    assert.match(JSON.stringify(resources.TaskRenewal.Properties.Policies), /ssm:GetParameter/);
    assert.doesNotMatch(JSON.stringify(resources.Task.Properties.Policies), /ssm:|renewals|private\/devices/);
});

test("schedule_renewalFailure_stillSelectsDailyValidation", () => {
    const states = resources.DailyWorkflow.Properties.Definition.States;
    const branch = states[states.Renew.Catch[0].Next];
    assert.equal(branch.Choices.find(choice => choice.StringEquals === "daily").Next, "Validate");
    assert.equal(states.Select.Choices.find(choice => choice.StringEquals === "verify").Next, "Validate");
    assert.equal(states[states.Validate.Next].Choices[0].Next, "RenewalFailed");
});
