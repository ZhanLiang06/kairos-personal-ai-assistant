/**
 * Turning files from a paste, a picker or a drop into things the API accepts.
 *
 * The limits here mirror src/api/attachments.py on purpose. The server is the
 * one that actually enforces them; these exist so a rejection arrives while
 * the image is still in the composer, where it can be removed, rather than
 * after a round trip.
 */

const ACCEPTED_MIME_TYPES = new Set([
  "image/png",
  "image/jpeg",
  "image/webp",
  "image/heic",
  "image/heif",
]);

export const MAX_IMAGES_PER_MESSAGE = 4;
const MAX_IMAGE_BYTES = 6 * 1024 * 1024;

/** The `accept` value for the file picker. On phones this offers the camera. */
export const FILE_PICKER_ACCEPT = "image/png,image/jpeg,image/webp,image/heic,image/heif";

let nextId = 0;

function readAsDataUrl(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = () => reject(new Error(`${file.name || "That image"} could not be read.`));
    reader.readAsDataURL(file);
  });
}

function describe(file) {
  // A pasted screenshot is usually called "image.png" or nothing at all.
  return file.name || "pasted image";
}

/**
 * Convert picked files into attachments, keeping the ones that pass.
 *
 * Returns both the attachments and a list of human-readable reasons for
 * anything dropped, so the composer can say why rather than silently
 * discarding an image the user believes they attached.
 */
export async function filesToAttachments(files, alreadyAttached = 0) {
  const attachments = [];
  const rejections = [];

  let room = MAX_IMAGES_PER_MESSAGE - alreadyAttached;

  for (const file of files) {
    if (!ACCEPTED_MIME_TYPES.has(file.type)) {
      // A dropped folder or a pasted text snippet lands here. Naming the type
      // is more useful than a generic "unsupported file".
      rejections.push(`${describe(file)} is not a supported image (${file.type || "unknown type"}).`);
      continue;
    }

    if (file.size > MAX_IMAGE_BYTES) {
      rejections.push(`${describe(file)} is larger than ${MAX_IMAGE_BYTES / (1024 * 1024)} MB.`);
      continue;
    }

    if (room <= 0) {
      rejections.push(`Only ${MAX_IMAGES_PER_MESSAGE} images can go in one message.`);
      break;
    }

    try {
      const dataUrl = await readAsDataUrl(file);
      attachments.push({
        // Local only. The server assigns the real id when it stores the file.
        id: `local-${nextId++}`,
        name: describe(file),
        mimeType: file.type,
        size: file.size,
        dataUrl,
        // Cheaper to render than the data URL, and revoked on removal.
        previewUrl: URL.createObjectURL(file),
      });
      room -= 1;
    } catch (readError) {
      rejections.push(readError.message);
    }
  }

  return { attachments, rejections };
}

/** Pull image files out of a paste. Covers Ctrl+V, Cmd+V and mobile paste. */
export function imageFilesFromClipboard(clipboardData) {
  if (!clipboardData) return [];

  // `files` is populated for a copied image in every browser that supports
  // pasting one; `items` is the fallback for Safari's older behaviour.
  const fromFiles = Array.from(clipboardData.files ?? []);
  if (fromFiles.length > 0) return fromFiles;

  return Array.from(clipboardData.items ?? [])
    .filter((item) => item.kind === "file" && item.type.startsWith("image/"))
    .map((item) => item.getAsFile())
    .filter(Boolean);
}

/** Release the object URLs an attachment list is holding. */
export function releaseAttachments(attachments) {
  for (const attachment of attachments) {
    if (attachment.previewUrl) URL.revokeObjectURL(attachment.previewUrl);
  }
}

/** The shape POST /chat/stream expects. */
export const toRequestImages = (attachments) =>
  attachments.map((attachment) => ({ data_url: attachment.dataUrl, name: attachment.name }));
