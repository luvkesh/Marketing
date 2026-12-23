import { unstable_rethrow } from "next/navigation";

/**
 * A read that only feeds one part of a page (a banner, a card, a count): when it fails the
 * part says it could not be loaded and the rest of the page still works. Null means "could
 * not be read", never zero or empty. Next.js's own signals (redirect to sign-in, not found)
 * still go through.
 */
export async function soft<T>(read: Promise<T>): Promise<T | null> {
  try {
    return await read;
  } catch (error) {
    unstable_rethrow(error);
    return null;
  }
}
