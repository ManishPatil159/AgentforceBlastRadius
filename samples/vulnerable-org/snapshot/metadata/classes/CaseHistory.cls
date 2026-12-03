/**
 * INTENTIONALLY VULNERABLE: R1 (system-mode escalation) in the Case query only.
 * Synthetic blast-radius sample.
 *
 * Sharing variant: with sharing. Entry point of the History action.
 * One class, two access modes: the Contact query is the safe control (user mode),
 * and the Case query runs in system mode, so only sharing rules limit it.
 */
public with sharing class CaseHistory {
    public class Request {
        @InvocableVariable(required=true label='Contact Email')
        public String contactEmail;
    }

    public class Response {
        @InvocableVariable(label='History')
        public String history;
    }

    @InvocableMethod(label='Get Case History')
    public static List<Response> getHistory(List<Request> requests) {
        Set<String> emails = new Set<String>();
        for (Request request : requests) {
            emails.add(request.contactEmail);
        }

        // SAFE CONTROL: user mode, limited by the running user's permissions.
        Map<Id, Contact> contacts = new Map<Id, Contact>(
            [SELECT Id, Email FROM Contact WHERE Email IN :emails WITH USER_MODE]
        );

        // INTENTIONALLY VULNERABLE: R1. System mode ignores object and field permissions.
        List<Case> cases = [
            SELECT ContactId, CaseNumber, Subject, Status
            FROM Case
            WHERE ContactId IN :contacts.keySet()
            WITH SYSTEM_MODE
            ORDER BY CaseNumber
            LIMIT 50
        ];

        List<Response> responses = new List<Response>();
        for (Request request : requests) {
            List<String> lines = new List<String>();
            for (Case record : cases) {
                if (contacts.get(record.ContactId).Email.equalsIgnoreCase(request.contactEmail)) {
                    lines.add(record.CaseNumber + ' ' + record.Status + ': ' + record.Subject);
                }
            }
            Response response = new Response();
            response.history = String.join(lines, '\n');
            responses.add(response);
        }
        return responses;
    }
}