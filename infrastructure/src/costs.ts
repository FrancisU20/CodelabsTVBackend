import { Stack, aws_budgets as budgets } from "aws-cdk-lib";
import type { notifier } from "./notifier";

export function costs(stack: Stack, notices: ReturnType<typeof notifier>["budgets"]) {
    const alerts = [["ACTUAL", 80], ["FORECASTED", 100]] as const;
    const budget = new budgets.CfnBudget(stack, "MonthlyBudget", {
        budget: { budgetName: "codelabs-tv-monthly-cost", budgetType: "COST", timeUnit: "MONTHLY",
            budgetLimit: { amount: 3, unit: "USD" } },
        notificationsWithSubscribers: alerts.map(([notificationType, threshold]) => ({
            notification: { notificationType, comparisonOperator: "GREATER_THAN", threshold, thresholdType: "PERCENTAGE" },
            subscribers: [{ subscriptionType: "SNS", address: notices.topic }]
        }))
    });
    budget.addResourceDependency(notices.access);
}
