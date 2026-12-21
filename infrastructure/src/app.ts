import { App, BootstraplessSynthesizer, RemovalPolicy, Stack, aws_budgets as costs, aws_ecr as ecr } from "aws-cdk-lib";
import { distribution } from "./distribution";
import { schedule } from "./schedule";
import { environment, registry } from "./settings";

const app = new App({ outdir: "cdk.out", analyticsReporting: false });
const stack = (name: string) => new Stack(app, name, {
    env: environment, synthesizer: new BootstraplessSynthesizer(), analyticsReporting: false
});
const images = stack("CodelabsTvRegistry");
const repository = new ecr.CfnRepository(images, "Images", {
    repositoryName: registry, imageTagMutability: "IMMUTABLE",
    lifecyclePolicy: { lifecyclePolicyText: JSON.stringify({ rules: [{
        rulePriority: 1, description: "Keep five recent builds",
        selection: { tagStatus: "any", countType: "imageCountMoreThan", countNumber: 5 }, action: { type: "expire" }
    }] }) }
});
repository.applyRemovalPolicy(RemovalPolicy.RETAIN);

const service = stack("CodelabsTvCatalog");
schedule(service, distribution(service));
new costs.CfnBudget(service, "MonthlyBudget", {
    budget: { budgetName: "codelabs-tv-monthly", budgetType: "COST", timeUnit: "MONTHLY",
        budgetLimit: { amount: 3, unit: "USD" } },
    notificationsWithSubscribers: [{
        notification: { notificationType: "ACTUAL", comparisonOperator: "GREATER_THAN", threshold: 100, thresholdType: "PERCENTAGE" },
        subscribers: [{ subscriptionType: "EMAIL", address: "aws-codelabs-tv-prod@codelabsecuador.com" }]
    }]
});
app.synth();
