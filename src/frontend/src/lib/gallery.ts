/**
 * URL of a gallery image in the backend API.
 *
 * The same URL is used to show the image and to delete it.
 */
export function galleryImageUrl(filename: string): string {
    return `/api/gallery/${encodeURIComponent(filename)}`;
}
