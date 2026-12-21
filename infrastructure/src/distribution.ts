import { CfnOutput, CfnParameter, RemovalPolicy, Stack, aws_cloudfront as cdn, aws_s3 as s3 } from "aws-cdk-lib";
import { account, bucket } from "./settings";

function catalogBucket(stack: Stack) {
    const origin = new s3.CfnBucket(stack, "Catalog", {
        bucketName: bucket, versioningConfiguration: { status: "Enabled" },
        publicAccessBlockConfiguration: {
            blockPublicAcls: true, blockPublicPolicy: true, ignorePublicAcls: true, restrictPublicBuckets: true
        },
        ownershipControls: { rules: [{ objectOwnership: "BucketOwnerEnforced" }] },
        bucketEncryption: { serverSideEncryptionConfiguration: [{ serverSideEncryptionByDefault: { sseAlgorithm: "AES256" } }] },
        lifecycleConfiguration: { rules: [
            { id: "RecoverVersions", status: "Enabled", noncurrentVersionExpiration: { noncurrentDays: 30 } },
            { id: "Verification", prefix: "catalog/verify/", status: "Enabled", expirationInDays: 7 }
        ] }
    });
    origin.applyRemovalPolicy(RemovalPolicy.RETAIN);
    return origin;
}

function readers(stack: Stack) {
    const publicKey = new cdn.CfnPublicKey(stack, "ReaderKey", {
        publicKeyConfig: {
            callerReference: "codelabs-tv-" + account, name: "codelabs-tv",
            encodedKey: new CfnParameter(stack, "PublicKey", { type: "String" }).valueAsString
        }
    });
    new CfnOutput(stack, "ReaderKeyId", { value: publicKey.ref });
    const group = new cdn.CfnKeyGroup(stack, "ReaderGroup", {
        keyGroupConfig: { name: "codelabs-tv", items: [publicKey.ref] }
    });
    return { group, keyId: publicKey.ref };
}

export function distribution(stack: Stack) {
    const origin = catalogBucket(stack);
    const control = new cdn.CfnOriginAccessControl(stack, "AccessControl", {
        originAccessControlConfig: { name: "codelabs-tv", originAccessControlOriginType: "s3",
            signingBehavior: "always", signingProtocol: "sigv4" }
    });
    const trusted = readers(stack);
    const delivery = new cdn.CfnDistribution(stack, "Delivery", {
        distributionConfig: {
            enabled: true, ipv6Enabled: true, httpVersion: "http2", comment: "Codelabs TV private catalog",
            origins: [{ id: "catalog", domainName: origin.attrRegionalDomainName,
                originAccessControlId: control.ref, s3OriginConfig: { originAccessIdentity: "" } }],
            defaultCacheBehavior: {
                targetOriginId: "catalog", allowedMethods: ["GET", "HEAD"], viewerProtocolPolicy: "https-only",
                trustedKeyGroups: [trusted.group.ref], cachePolicyId: cdn.CachePolicy.CACHING_DISABLED.cachePolicyId
            },
            customErrorResponses: [403, 404].map(errorCode => ({ errorCode, errorCachingMinTtl: 0 }))
        }
    });
    protectBucket(stack, origin, delivery);
    new CfnOutput(stack, "CatalogDomain", { value: delivery.attrDomainName });
    return { domain: delivery.attrDomainName, keyId: trusted.keyId };
}

function protectBucket(stack: Stack, origin: s3.CfnBucket, delivery: cdn.CfnDistribution) {
    new s3.CfnBucketPolicy(stack, "OriginPolicy", {
        bucket: origin.ref, policyDocument: { Version: "2012-10-17", Statement: [
            { Effect: "Allow", Principal: { Service: "cloudfront.amazonaws.com" }, Action: "s3:GetObject",
                Resource: [origin.attrArn + "/catalog/*/liquid-*", origin.attrArn + "/catalog/daily/renewals/*.bin"],
                Condition: { StringEquals: { "AWS:SourceArn": "arn:aws:cloudfront::" + account + ":distribution/" + delivery.ref } } },
            { Effect: "Deny", Principal: "*", Action: "s3:*", Resource: [origin.attrArn, origin.attrArn + "/*"],
                Condition: { Bool: { "aws:SecureTransport": "false" } } }
        ] }
    });
}
