/**
 * INTENTIONALLY VULNERABLE: R1 (system-mode escalation). Synthetic blast-radius sample.
 *
 * Sharing variant: no declaration, saved at API 68.0, no parent class (expected: with
 * sharing). Entry point of the TagCase action.
 */
public class CaseTagger {
    public class Request {
        @InvocableVariable(required=true label='Case Number')
        public String caseNumber;

        @InvocableVariable(required=true label='Priority')
        public String priority;
    }

    public class Response {
        @InvocableVariable(label='Outcome')
        public String outcome;
    }

    @InvocableMethod(label='Set Case Priority')
    public static List<Response> setPriority(List<Request> requests) {
        Map<String, String> priorities = new Map<String, String>();
        for (Request request : requests) {
            priorities.put(request.caseNumber, request.priority);
        }

        List<Case> cases = [
            SELECT Id, CaseNumber, Priority
            FROM Case
            WHERE CaseNumber IN :priorities.keySet()
            WITH SYSTEM_MODE
        ];
        for (Case record : cases) {
            record.Priority = priorities.get(record.CaseNumber);
        }
        update as system cases;

        List<Response> responses = new List<Response>();
        for (Request request : requests) {
            Response response = new Response();
            response.outcome = 'Priority updated.';
            responses.add(response);
        }
        return responses;
    }
}