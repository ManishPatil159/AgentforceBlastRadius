/**
 * INTENTIONALLY VULNERABLE: R1 (system-mode escalation). Synthetic blast-radius sample.
 *
 * Sharing variant: inherited sharing. Reached two ways, which resolve differently:
 * directly by the AddNote action (entry point), and from the Close_Case Flow
 * (called, in the Flow's system context without sharing).
 */
public inherited sharing class CaseNoteWriter {
    public class Request {
        @InvocableVariable(required=true label='Case Number')
        public String caseNumber;

        @InvocableVariable(required=true label='Note')
        public String note;
    }

    public class Response {
        @InvocableVariable(label='Outcome')
        public String outcome;
    }

    @InvocableMethod(label='Add Internal Case Note')
    public static List<Response> addNotes(List<Request> requests) {
        Map<String, String> notes = new Map<String, String>();
        for (Request request : requests) {
            notes.put(request.caseNumber, request.note);
        }

        List<Case> cases = [
            SELECT Id, CaseNumber, Internal_Notes__c
            FROM Case
            WHERE CaseNumber IN :notes.keySet()
            WITH SYSTEM_MODE
        ];
        for (Case record : cases) {
            record.Internal_Notes__c = notes.get(record.CaseNumber);
        }
        update as system cases;

        List<Response> responses = new List<Response>();
        for (Request request : requests) {
            Response response = new Response();
            response.outcome = 'Note saved.';
            responses.add(response);
        }
        return responses;
    }
}