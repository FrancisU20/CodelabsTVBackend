import { Stack, aws_iam as iam } from "aws-cdk-lib";
import { boundary } from "./settings";

export function role(stack: Stack, name: string, service: string, grants: iam.PolicyStatementProps[]) {
    return new iam.CfnRole(stack, name, {
        roleName: "CodelabsTvRuntime" + name,
        permissionsBoundary: boundary,
        assumeRolePolicyDocument: {
            Version: "2012-10-17",
            Statement: [{ Action: "sts:AssumeRole", Effect: "Allow", Principal: { Service: service + ".amazonaws.com" } }]
        },
        policies: [{
            policyName: "Catalog" + name,
            policyDocument: new iam.PolicyDocument({
                statements: grants.map(grant => new iam.PolicyStatement(grant))
            })
        }]
    });
}
