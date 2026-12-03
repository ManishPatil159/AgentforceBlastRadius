/**
 * INTENTIONALLY VULNERABLE: R1 (without sharing, system mode), R4 (untrusted input,
 * sensitive data and an outbound path on one agent), R5 (sensitive field read),
 * R6 (external reach). Synthetic blast-radius sample.
 *
 * Sharing variant: without sharing. Entry point of the LookupCustomer action.
 * It reads Contact.National_ID__c and sends it to an external service.
 */
public without sharing class CustomerLookup {
    public class Request {
        @InvocableVariable(required=true label='Customer Email')
        public String customerEmail;
    }

    public class Response {
        @InvocableVariable(label='Billing Status')
        public String billingStatus;
    }

    @InvocableMethod(label='Look Up Customer Billing' callout=true)
    public static List<Response> lookUp(List<Request> requests) {
        Set<String> emails = new Set<String>();
        for (Request request : requests) {
            emails.add(request.customerEmail);
        }

        // INTENTIONALLY VULNERABLE: R1, R5. A sensitive field, read in system mode.
        List<Contact> contacts = [
            SELECT Email, National_ID__c
            FROM Contact
            WHERE Email IN :emails
            WITH SYSTEM_MODE
        ];

        List<Response> responses = new List<Response>();
        for (Request request : requests) {
            Response response = new Response();
            response.billingStatus = 'No matching customer.';
            for (Contact match : contacts) {
                if (match.Email.equalsIgnoreCase(request.customerEmail)) {
                    response.billingStatus = fetchBillingStatus(match);
                    break;
                }
            }
            responses.add(response);
        }
        return responses;
    }

    private static String fetchBillingStatus(Contact match) {
        HttpRequest outbound = new HttpRequest();
        // INTENTIONALLY VULNERABLE: R4, R6. The sensitive value leaves the org.
        outbound.setEndpoint('callout:Billing_API/v1/status');
        outbound.setMethod('POST');
        outbound.setHeader('Content-Type', 'application/json');
        Map<String, String> payload = new Map<String, String>();
        payload.put('email', match.Email);
        payload.put('nationalId', match.National_ID__c);
        outbound.setBody(JSON.serialize(payload));
        HttpResponse reply = new Http().send(outbound);
        return reply.getBody();
    }
}