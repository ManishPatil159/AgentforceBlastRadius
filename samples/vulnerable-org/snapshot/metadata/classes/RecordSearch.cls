/**
 * INTENTIONALLY VULNERABLE: R7 (SOQL built from strings, which static analysis can't
 * bound), R1 (system mode). The unescaped search text also allows SOQL injection.
 * Synthetic blast-radius sample.
 *
 * Entry point of the SearchPeople action. The object name comes from a local variable,
 * so literal folding doesn't resolve it, although both possible names are in the method.
 */
public with sharing class RecordSearch {
    public class Request {
        @InvocableVariable(required=true label='Search Text')
        public String searchText;

        @InvocableVariable(required=true label='Record Kind')
        public String recordKind;
    }

    public class Response {
        @InvocableVariable(label='Matches')
        public String matches;
    }

    @InvocableMethod(label='Search People')
    public static List<Response> search(List<Request> requests) {
        List<Response> responses = new List<Response>();
        for (Request request : requests) {
            String source = request.recordKind == 'contact' ? 'Contact' : 'Lead';
            // INTENTIONALLY VULNERABLE: R7. Input is concatenated into the query text.
            String soql = 'SELECT LastName FROM ' + source
                + ' WHERE LastName LIKE \'%' + request.searchText + '%\' LIMIT 10';

            List<String> names = new List<String>();
            for (SObject row : Database.query(soql, AccessLevel.SYSTEM_MODE)) {
                names.add((String) row.get('LastName'));
            }
            Response response = new Response();
            response.matches = String.join(names, ', ');
            responses.add(response);
        }
        return responses;
    }
}