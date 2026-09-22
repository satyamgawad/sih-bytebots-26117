#include <math.h>
#include <stdio.h>
#include <stdlib.h>

@import AppKit;
@import Foundation;
@import ImageIO;
@import PDFKit;

static void Fail(NSString *message) {
    fprintf(stderr, "%s\n", message.UTF8String);
    exit(1);
}

static CGImageRef CreatePageImage(NSString *pdfPath, NSInteger pageNumber, NSError **error) {
    if (pageNumber < 1) {
        if (error) *error = [NSError errorWithDomain:@"SovereignWorkbench" code:1 userInfo:nil];
        return NULL;
    }
    PDFDocument *document = [[PDFDocument alloc] initWithURL:[NSURL fileURLWithPath:pdfPath]];
    PDFPage *page = document ? [document pageAtIndex:pageNumber - 1] : nil;
    if (!page) {
        if (error) *error = [NSError errorWithDomain:@"SovereignWorkbench" code:2 userInfo:nil];
        return NULL;
    }
    NSRect bounds = [page boundsForBox:kPDFDisplayBoxMediaBox];
    if (bounds.size.width <= 0 || bounds.size.height <= 0) {
        if (error) *error = [NSError errorWithDomain:@"SovereignWorkbench" code:3 userInfo:nil];
        return NULL;
    }
    CGFloat scale = MAX(1.0, 2200.0 / MAX(bounds.size.width, bounds.size.height));
    size_t width = MAX(1, (size_t)ceil(bounds.size.width * scale));
    size_t height = MAX(1, (size_t)ceil(bounds.size.height * scale));
    CGColorSpaceRef colorSpace = CGColorSpaceCreateDeviceRGB();
    CGContextRef context = CGBitmapContextCreate(
        NULL, width, height, 8, 0, colorSpace, (CGBitmapInfo)kCGImageAlphaPremultipliedLast
    );
    CGColorSpaceRelease(colorSpace);
    if (!context) {
        if (error) *error = [NSError errorWithDomain:@"SovereignWorkbench" code:4 userInfo:nil];
        return NULL;
    }
    CGContextSetRGBFillColor(context, 1, 1, 1, 1);
    CGContextFillRect(context, CGRectMake(0, 0, width, height));
    CGContextSaveGState(context);
    CGContextScaleCTM(context, scale, scale);
    [page drawWithBox:kPDFDisplayBoxMediaBox toContext:context];
    CGContextRestoreGState(context);
    CGImageRef image = CGBitmapContextCreateImage(context);
    CGContextRelease(context);
    if (!image && error) *error = [NSError errorWithDomain:@"SovereignWorkbench" code:5 userInfo:nil];
    return image;
}

static BOOL WritePng(CGImageRef image, NSString *outputPath, NSError **error) {
    CGImageDestinationRef destination = CGImageDestinationCreateWithURL(
        (__bridge CFURLRef)[NSURL fileURLWithPath:outputPath], CFSTR("public.png"), 1, NULL
    );
    if (!destination) {
        if (error) *error = [NSError errorWithDomain:@"SovereignWorkbench" code:6 userInfo:nil];
        return NO;
    }
    CGImageDestinationAddImage(destination, image, NULL);
    BOOL succeeded = CGImageDestinationFinalize(destination);
    CFRelease(destination);
    if (!succeeded && error) *error = [NSError errorWithDomain:@"SovereignWorkbench" code:7 userInfo:nil];
    return succeeded;
}

int main(int argc, const char * argv[]) {
    @autoreleasepool {
        if (argc < 5) Fail(@"Usage: macos_document_helper render <pdf-path> <page-number> <png-output-path>");
        NSString *operation = [NSString stringWithUTF8String:argv[1]];
        NSString *pdfPath = [NSString stringWithUTF8String:argv[2]];
        NSInteger pageNumber = [[NSString stringWithUTF8String:argv[3]] integerValue];
        NSError *error = nil;
        CGImageRef image = CreatePageImage(pdfPath, pageNumber, &error);
        if (!image) Fail(@"The requested PDF page could not be processed locally.");
        if ([operation isEqualToString:@"render"] && argc == 5) {
            BOOL written = WritePng(image, [NSString stringWithUTF8String:argv[4]], &error);
            CGImageRelease(image);
            if (!written) Fail(@"The requested PDF page could not be processed locally.");
            return 0;
        }
        CGImageRelease(image);
        Fail(@"Usage: macos_document_helper render <pdf-path> <page-number> <png-output-path>");
    }
}
