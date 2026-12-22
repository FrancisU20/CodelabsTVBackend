import { App, BootstraplessSynthesizer, RemovalPolicy, Stack, aws_ecr as ecr } from "aws-cdk-lib";
import { alarms } from "./alarms";
import { costs } from "./costs";
import { distribution } from "./distribution";
import { notifier } from "./notifier";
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
const notices = notifier(service);
alarms(service, notices.arn);
costs(service, notices.budgets);
app.synth();
