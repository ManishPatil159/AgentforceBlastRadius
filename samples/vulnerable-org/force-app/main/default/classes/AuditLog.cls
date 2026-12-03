/**
 * INTENTIONALLY VULNERABLE: R1 (system-mode escalation). Synthetic blast-radius sample.
 *
 * Sharing variant: no declaration, saved at API 61.0, extends a without sharing parent
 * saved at API 68.0 (expected: without sharing, because the declaring ancestor wins).
 * Entry point of the LogContact action.
 */
public class AuditLog extends AuditBase {
    public class Request {
        @InvocableVariable(required=true label='Detail')
        public String detail;
    }

    public class Response {
        @InvocableVariable(label='Outcome')
        public String outcome;
    }

    @InvocableMethod(label='Log Customer Contact')
    public static List<Response> logContacts(List<Request> requests) {
        List<Agent_Audit__c> entries = new List<Agent_Audit__c>();
        for (Request request : requests) {
            entries.add(AuditBase.newEntry(request.detail));
        }
        insert as system entries;

        List<Response> responses = new List<Response>();
        for (Request request : requests) {
            Response response = new Response();
            response.outcome = 'Logged.';
            responses.add(response);
        }
        return responses;
    }
}