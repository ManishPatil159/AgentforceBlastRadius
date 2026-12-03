/**
 * Synthetic blast-radius sample. Parent of LeadFinder.
 *
 * Sharing variant: no declaration, saved at API 68.0. It touches no data.
 */
public virtual class LeadFinderBase {
    public static String normalize(String value) {
        return value == null ? '' : value.trim().toLowerCase();
    }
}