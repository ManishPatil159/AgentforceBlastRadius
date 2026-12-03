/**
 * INTENTIONALLY VULNERABLE: R1 (declares without sharing). Synthetic blast-radius sample.
 *
 * Parent of AuditLog. Sharing variant: without sharing, saved at API 68.0.
 */
public without sharing virtual class AuditBase {
    public static Agent_Audit__c newEntry(String detail) {
        return new Agent_Audit__c(Detail__c = detail.abbreviate(255));
    }
}