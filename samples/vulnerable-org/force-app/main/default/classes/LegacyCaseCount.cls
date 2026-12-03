/**
 * INTENTIONALLY VULNERABLE: R1 (system-mode escalation). Synthetic blast-radius sample.
 *
 * Sharing variant: no declaration, saved at API 61.0, no parent class.
 * Reached two ways: directly by the CountOpen action (entry point: without sharing),
 * and from the Review_Lead Flow (called: the caller's mode).
 * The query states no access mode on purpose: at this API version that is system mode.
 */
public class LegacyCaseCount {
    public class Request {
        @InvocableVariable(required=true label='Case Status')
        public String caseStatus;
    }

    public class Response {
        @InvocableVariable(label='Case Count')
        public String caseCount;
    }

    @InvocableMethod(label='Count Cases By Status')
    public static List<Response> countCases(List<Request> requests) {
        Set<String> statuses = new Set<String>();
        for (Request request : requests) {
            statuses.add(request.caseStatus);
        }

        Map<String, Integer> counts = new Map<String, Integer>();
        for (AggregateResult row : [
            SELECT Status status, COUNT(Id) total
            FROM Case
            WHERE Status IN :statuses
            GROUP BY Status
        ]) {
            counts.put((String) row.get('status'), (Integer) row.get('total'));
        }

        List<Response> responses = new List<Response>();
        for (Request request : requests) {
            Integer total = counts.get(request.caseStatus);
            Response response = new Response();
            response.caseCount = String.valueOf(total == null ? 0 : total);
            responses.add(response);
        }
        return responses;
    }
}