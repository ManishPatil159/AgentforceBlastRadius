/**
 * INTENTIONALLY VULNERABLE: R1 (system-mode escalation), R4 (reads Lead text that
 * Web-to-Lead lets outsiders write). Synthetic blast-radius sample.
 *
 * Sharing variant: no declaration, saved at API 61.0, extends an undeclared parent
 * saved at API 68.0 (expected: with sharing, because the chain reaches API 67.0 or
 * later). Entry point of the FindLead action.
 */
public class LeadFinder extends LeadFinderBase {
    public class Request {
        @InvocableVariable(required=true label='Lead Email')
        public String leadEmail;
    }

    public class Response {
        @InvocableVariable(label='Lead Summary')
        public String leadSummary;
    }

    @InvocableMethod(label='Find Lead')
    public static List<Response> findLeads(List<Request> requests) {
        Set<String> emails = new Set<String>();
        for (Request request : requests) {
            emails.add(LeadFinderBase.normalize(request.leadEmail));
        }

        List<Lead> leads = [
            SELECT Email, Company, Status, Description
            FROM Lead
            WHERE Email IN :emails
            WITH SYSTEM_MODE
        ];

        List<Response> responses = new List<Response>();
        for (Request request : requests) {
            Response response = new Response();
            response.leadSummary = 'No matching lead.';
            for (Lead match : leads) {
                if (LeadFinderBase.normalize(match.Email)
                        == LeadFinderBase.normalize(request.leadEmail)) {
                    response.leadSummary =
                        match.Company + ' (' + match.Status + '): ' + match.Description;
                    break;
                }
            }
            responses.add(response);
        }
        return responses;
    }
}