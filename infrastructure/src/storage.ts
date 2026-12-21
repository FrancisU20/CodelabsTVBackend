import { Stack, RemovalPolicy, aws_ec2 as network, aws_efs as efs } from "aws-cdk-lib";
import { subnet, vpc } from "./settings";

const nfs = 2049;

export function storage(stack: Stack) {
    const filesystem = new efs.CfnFileSystem(stack, "History", {
        encrypted: true, throughputMode: "bursting", backupPolicy: { status: "DISABLED" },
        fileSystemPolicy: {
            Version: "2012-10-17",
            Statement: [
                { Effect: "Deny", Principal: "*", Action: "elasticfilesystem:Client*", Resource: "*",
                    Condition: { Bool: { "aws:SecureTransport": "false" } } },
                { Effect: "Deny", Principal: "*", Action: "elasticfilesystem:ClientRootAccess", Resource: "*" }
            ]
        }
    });
    filesystem.applyRemovalPolicy(RemovalPolicy.RETAIN);
    const access = new efs.CfnAccessPoint(stack, "PrivateArea", {
        fileSystemId: filesystem.ref,
        posixUser: { uid: "10001", gid: "10001" },
        rootDirectory: { path: "/tv", creationInfo: { ownerUid: "10001", ownerGid: "10001", permissions: "700" } }
    });
    const taskGroup = new network.CfnSecurityGroup(stack, "ValidatorNetwork", {
        vpcId: vpc, groupDescription: "Outbound validator without inbound services",
        securityGroupEgress: [[80, 80], [443, 443], [1024, 65535]].map(([fromPort, toPort]) =>
            ({ ipProtocol: "tcp", fromPort, toPort, cidrIp: "0.0.0.0/0" }))
    });
    const volumeGroup = new network.CfnSecurityGroup(stack, "HistoryNetwork", {
        vpcId: vpc, groupDescription: "NFS from the validator only",
        securityGroupIngress: [{ ipProtocol: "tcp", fromPort: nfs, toPort: nfs, sourceSecurityGroupId: taskGroup.attrGroupId }],
        securityGroupEgress: [{ ipProtocol: "tcp", fromPort: nfs, toPort: nfs, cidrIp: "127.0.0.1/32" }]
    });
    const mount = new efs.CfnMountTarget(stack, "Mount", {
        fileSystemId: filesystem.ref, subnetId: subnet, securityGroups: [volumeGroup.attrGroupId]
    });
    return { filesystem, access, taskGroup, mount };
}
