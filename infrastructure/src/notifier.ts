import { CfnParameter, RemovalPolicy, Stack, aws_iam as iam, aws_lambda as lambda, aws_logs as logs, aws_sns as sns } from "aws-cdk-lib";
import { role } from "./roles";
import { account, bucket, budgetTopic, domain, noticeTopic, notifierLogGroup, notifierName, recipient, region } from "./settings";

const sender = "alerts@" + domain;

function backup(stack: Stack) {
    return new sns.CfnTopic(stack, "NoticeBackup", {
        topicName: noticeTopic, subscription: [{ protocol: "email", endpoint: recipient }]
    });
}

function permissions(stack: Stack, topic: sns.CfnTopic) {
    const group = new logs.CfnLogGroup(stack, "NotifierLogs", { logGroupName: notifierLogGroup, retentionInDays: 30 });
    group.applyRemovalPolicy(RemovalPolicy.RETAIN_ON_UPDATE_OR_DELETE);
    const identities = [domain, recipient].map(name => "arn:aws:ses:" + region + ":" + account + ":identity/" + name);
    return role(stack, "AlarmNotifier", "lambda", [
        { actions: ["logs:CreateLogStream", "logs:PutLogEvents"], resources: [group.attrArn] },
        { actions: ["ses:SendEmail"], resources: identities, conditions: { StringEquals: { "ses:FromAddress": sender } } },
        { actions: ["sns:Publish"], resources: [topic.ref] }
    ]);
}

function budgets(stack: Stack, notifier: lambda.CfnFunction) {
    const topic = new sns.CfnTopic(stack, "BudgetNotices", { topicName: budgetTopic });
    const access = new sns.CfnTopicPolicy(stack, "BudgetNoticesAccess", {
        topics: [topic.ref], policyDocument: new iam.PolicyDocument({ statements: [new iam.PolicyStatement({
            principals: [new iam.ServicePrincipal("budgets.amazonaws.com")], actions: ["sns:Publish"], resources: [topic.ref],
            conditions: { StringEquals: { "aws:SourceAccount": account } }
        })] })
    });
    new lambda.CfnPermission(stack, "BudgetInvocation", {
        action: "lambda:InvokeFunction", functionName: notifier.attrArn, principal: "sns.amazonaws.com", sourceArn: topic.ref
    });
    new sns.CfnSubscription(stack, "BudgetSubscription", { topicArn: topic.ref, protocol: "lambda", endpoint: notifier.attrArn });
    return { topic: topic.ref, access };
}

export function notifier(stack: Stack) {
    const topic = backup(stack);
    const code = new CfnParameter(stack, "NotifierCode", { type: "String", allowedPattern: "deployments/alarm-notifier-[a-f0-9]{40}[.]zip" });
    const target = new lambda.CfnFunction(stack, "NotifierFunction", {
        functionName: notifierName, runtime: "python3.14", architectures: ["arm64"], handler: "alarm_notice_handler.handler",
        role: permissions(stack, topic).attrArn, memorySize: 256, timeout: 20,
        code: { s3Bucket: bucket, s3Key: code.valueAsString }, loggingConfig: { logGroup: notifierLogGroup },
        environment: { variables: {
            ALARM_SYSTEM: "Codelabs TV", ALARM_ENVIRONMENT: "Producción", ALARM_SENDER: "Alertas Codelabs <" + sender + ">",
            ALARM_RECIPIENT: recipient, ALARM_TOPIC: topic.ref
        } }
    });
    new lambda.CfnEventInvokeConfig(stack, "NotifierFailure", {
        functionName: target.ref, qualifier: "$LATEST", destinationConfig: { onFailure: { destination: topic.ref } }
    });
    return { arn: target.attrArn, budgets: budgets(stack, target) };
}
