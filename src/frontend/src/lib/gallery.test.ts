import { galleryImageUrl } from "./gallery";

describe("galleryImageUrl", () => {
    it("matches the backend route of a gallery image", () => {
        expect(galleryImageUrl("photo.png")).toBe("/api/gallery/photo.png");
    });

    it("does not use the list route", () => {
        expect(galleryImageUrl("photo.png")).not.toContain("/images/");
    });

    it("encodes characters that are not safe in a path", () => {
        expect(galleryImageUrl("my photo#1.png")).toBe(
            "/api/gallery/my%20photo%231.png",
        );
    });
});
