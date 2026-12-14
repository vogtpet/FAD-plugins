## ---------------------------------------------------------------------------
## FAD Change: compare two FAD status rasters
## ---------------------------------------------------------------------------

fad_change_tag <- function(r) {
  tags <- terra::metags(r)
  if (is.null(tags) || nrow(tags) == 0L) return(NULL)
  row <- tags[tags$name == "TIFFTAG_IMAGEDESCRIPTION", , drop = FALSE]
  if (nrow(row) == 0L) return(NULL)
  raw <- row$value[1]
  match <- regmatches(raw, regexec("GTB_FOS\\s*,\\s*<([^>]+)>", raw))[[1]]
  if (length(match) >= 2L) {
    parts <- trimws(strsplit(match[2], ",")[[1]])
    if (length(parts) < 6L) return(NULL)
    return(list(raw = raw, format = "pyguidos",
                tiftype = parts[1], for_thres = parts[2], connect = parts[3],
                method = parts[4], pxlsize = parts[5], wsize = parts[6]))
  }
  if (grepl("^\\s*GTB_FOS", raw)) {
    source <- tryCatch(terra::sources(r)[1], error = function(e) "")
    stem <- tools::file_path_sans_ext(basename(source))
    found <- regmatches(stem, regexec("fad[^/]*_([0-9]+)$", stem))[[1]]
    wsize <- if (length(found) >= 2L) found[2] else NA_character_
    return(list(raw = raw, format = "gtb", wsize = wsize))
  }
  NULL
}

fad_change_check <- function(a, b) {
  ta <- fad_change_tag(a)
  tb <- fad_change_tag(b)
  if (is.null(ta) || is.null(tb)) {
    stop("Both inputs must be FAD status rasters (GTB_FOS tag).", call. = FALSE)
  }
  if (identical(ta$format, "pyguidos") && identical(tb$format, "pyguidos")) {
    for (key in c("tiftype", "for_thres", "connect", "method", "pxlsize", "wsize")) {
      if (!identical(ta[[key]], tb[[key]])) {
        stop(sprintf("The two FAD status rasters have different parameters (%s: %s vs %s).",
                     key, ta[[key]], tb[[key]]), call. = FALSE)
      }
    }
  } else if (!is.na(ta$wsize) && !is.na(tb$wsize) && !identical(ta$wsize, tb$wsize)) {
    stop(sprintf("The two FAD status rasters use different window sizes (%s vs %s).",
                 ta$wsize, tb$wsize), call. = FALSE)
  }
  if (!isTRUE(terra::compareGeom(a, b, stopOnError = FALSE))) {
    stop("The two FAD status rasters must have the same grid, extent and CRS.",
         call. = FALSE)
  }
  list(a = ta, b = tb)
}

fad_change_compute <- function(a, b) {
  va <- as.integer(terra::values(a, mat = FALSE))
  vb <- as.integer(terra::values(b, mat = FALSE))
  n <- length(va)
  out <- rep(102L, n)
  out[va == 101 & vb <= 100] <- 250L
  out[va <= 101 & vb == 101] <- 251L
  both <- va <= 100 & vb <= 100
  out[both] <- 100L + va[both] - vb[both]
  out[va == 102 | vb == 102] <- 254L
  out[va %in% c(105, 106) | vb %in% c(105, 106)] <- 253L
  out[va == 101 & vb == 101] <- 252L
  # terra normalises orientation on read and writes north-up GeoTIFFs, so the
  # assigned values already follow the input's map orientation. Do not flip:
  # an extra flip turns north-up GTB results upside down.
  result <- a
  terra::values(result) <- out
  list(raster = result,
       stats = fad_change_statistics(va, vb, out))
}

fad_change_aggregate <- function(matrix, groups) {
  out <- matrix(0, length(groups), length(groups))
  for (i in seq_along(groups)) {
    for (j in seq_along(groups)) {
      out[i, j] <- sum(matrix[groups[[i]], groups[[j]], drop = FALSE])
    }
  }
  out
}

fad_change_statistics <- function(va, vb, out) {
  matrix <- table(factor(va, levels = 0:106),
                  factor(vb, levels = 0:106))
  dimnames(matrix) <- NULL
  matrix <- matrix(matrix, nrow = 107, ncol = 107)

  land <- fad_change_aggregate(matrix, list(1:101, c(102, 106, 107), 103))
  classes <- fad_change_aggregate(matrix, list(c(102, 106, 107), 1:10, 11:40,
                                               41:60, 61:90, 91:101))
  fg_ab <- land[1, 1]
  ua_ab <- sum(land[1:2, 1:2])
  totals_a <- rowSums(land)
  totals_b <- colSums(land)
  fg_a <- totals_a[1]; fg_b <- totals_b[1]
  bg_a <- sum(matrix[102, ]); bg_b <- sum(matrix[, 102])
  bg3_a <- sum(matrix[106, ]); bg3_b <- sum(matrix[, 106])
  bg4_a <- sum(matrix[107, ]); bg4_b <- sum(matrix[, 107])
  miss_a <- totals_a[3]; miss_b <- totals_b[3]

  class_a <- rowSums(classes); class_b <- colSums(classes)
  diagonal <- sum(diag(classes)[2:6])
  increase <- sum(classes[upper.tri(classes)])
  decrease <- sum(classes[lower.tri(classes)])

  sum_a <- sum((0:100) * rowSums(matrix)[1:101])
  sum_b <- sum((0:100) * colSums(matrix)[1:101])
  ru_a <- fg_a + totals_a[2]; ru_b <- fg_b + totals_b[2]
  fad_a <- if (fg_a > 0) sum_a / fg_a else 0
  fad_b <- if (fg_b > 0) sum_b / fg_b else 0
  avcon_a <- if (ru_a > 0) sum_a / ru_a else 0
  avcon_b <- if (ru_b > 0) sum_b / ru_b else 0

  freq <- tabulate(out + 1L, nbins = 256L)
  change <- list(
    high_decrease = sum(freq[1:80]),
    medium_decrease = sum(freq[81:90]),
    low_decrease = sum(freq[91:99]),
    insignificant = sum(freq[100:102]),
    low_increase = sum(freq[103:111]),
    medium_increase = sum(freq[112:121]),
    high_increase = sum(freq[122:201]),
    fg_gain = freq[251], fg_loss = freq[252],
    bg_stable = freq[253], special = freq[254], missing = freq[255]
  )

  list(frequency = freq[1:256], fg_ab = fg_ab, ua_ab = ua_ab,
       fg_a = fg_a, fg_b = fg_b, bg_a = bg_a, bg_b = bg_b,
       bg3_a = bg3_a, bg3_b = bg3_b, bg4_a = bg4_a, bg4_b = bg4_b,
       miss_a = miss_a, miss_b = miss_b,
       class_a = class_a[2:6], class_b = class_b[2:6],
       diagonal = diagonal, increase = increase, decrease = decrease,
       fad_a = fad_a, fad_b = fad_b, avcon_a = avcon_a, avcon_b = avcon_b,
       change = change, land_matrix = land, class_matrix = classes)
}

fad_change_write <- function(result, stats, path, tag_a, palette, version) {
  out <- result
  terra::coltab(out) <- palette[, c("value", "red", "green", "blue", "alpha")]
  new_tag <- sub("GTB_FOS", "GTB_FOSCHANGE", tag_a, fixed = TRUE)
  terra::metags(out) <- c(
    TIFFTAG_IMAGEDESCRIPTION = new_tag,
    TIFFTAG_SOFTWARE = paste("FAD-plugins", version))
  terra::writeRaster(out, path, datatype = "INT1U", overwrite = TRUE,
                     gdal = c("COMPRESS=LZW", "PREDICTOR=2"))
  invisible(path)
}

fad_change_write_stats <- function(stats, stem, palette, path_a, path_b,
                                   path_out) {
  fg <- stats$fg_ab
  proportions <- if (fg > 0) stats$frequency[1:201] / fg * 100 else rep(0, 201)
  csv <- data.frame(
    pixel_value = 0:200,
    Delta_FAD = 100:(-100),
    pixel_count = stats$frequency[1:201],
    foreground_proportion = sprintf("%.6f", proportions))
  utils::write.csv(csv, paste0(stem, ".csv"), row.names = FALSE, quote = FALSE)

  lines <- c(
    "FAD CHANGE - Foreground Area Density change",
    "===========================================",
    "",
    paste("Input A         :", basename(path_a)),
    paste("Input B         :", basename(path_b)),
    paste("Output          :", basename(path_out)),
    "",
    "Input pixels                         A          B",
    sprintf("Foreground                %12d %10d", stats$fg_a, stats$fg_b),
    sprintf("Background                %12d %10d", stats$bg_a, stats$bg_b),
    sprintf("Missing                   %12d %10d", stats$miss_a, stats$miss_b),
    sprintf("Special background 3      %12d %10d", stats$bg3_a, stats$bg3_b),
    sprintf("Special background 4      %12d %10d", stats$bg4_a, stats$bg4_b),
    "",
    "Classes                              A          B",
    sprintf("Rare                      %12d %10d", stats$class_a[1], stats$class_b[1]),
    sprintf("Patchy                    %12d %10d", stats$class_a[2], stats$class_b[2]),
    sprintf("Transitional              %12d %10d", stats$class_a[3], stats$class_b[3]),
    sprintf("Dominant                  %12d %10d", stats$class_a[4], stats$class_b[4]),
    sprintf("Interior                  %12d %10d", stats$class_a[5], stats$class_b[5]),
    "",
    sprintf("Class matrix: unchanged %d, increase %d, decrease %d",
            stats$diagonal, stats$increase, stats$decrease),
    sprintf("FAD_av   A %.6f   B %.6f   change %+.6f",
            stats$fad_a, stats$fad_b, stats$fad_b - stats$fad_a),
    sprintf("AVcon    A %.6f   B %.6f   change %+.6f",
            stats$avcon_a, stats$avcon_b, stats$avcon_b - stats$avcon_a),
    "",
    "Change tiers (pixels)",
    sprintf("High decrease      %d", stats$change$high_decrease),
    sprintf("Medium decrease    %d", stats$change$medium_decrease),
    sprintf("Low decrease       %d", stats$change$low_decrease),
    sprintf("Insignificant      %d", stats$change$insignificant),
    sprintf("Low increase       %d", stats$change$low_increase),
    sprintf("Medium increase    %d", stats$change$medium_increase),
    sprintf("High increase      %d", stats$change$high_increase),
    sprintf("Foreground gain    %d", stats$change$fg_gain),
    sprintf("Foreground loss    %d", stats$change$fg_loss),
    sprintf("Stable background  %d", stats$change$bg_stable),
    sprintf("Missing            %d", stats$change$missing),
    "",
    "Land change matrix (rows A, columns B)"
  )
  for (i in seq_len(nrow(stats$land_matrix))) {
    lines <- c(lines, paste(" ", paste(sprintf("%10d", stats$land_matrix[i, ]), collapse = " ")))
  }
  lines <- c(lines, "", "Class change matrix (rows A, columns B)")
  for (i in seq_len(nrow(stats$class_matrix))) {
    lines <- c(lines, paste(" ", paste(sprintf("%10d", stats$class_matrix[i, ]), collapse = " ")))
  }
  writeLines(lines, paste0(stem, ".txt"))

  colors <- grDevices::rgb(palette$red[1:201], palette$green[1:201],
                           palette$blue[1:201], maxColorValue = 255)
  grDevices::png(paste0(stem, ".png"), width = 900, height = 520, res = 110)
  graphics::barplot(
    proportions, col = colors, border = NA, names.arg = ifelse((0:200) %% 25 == 0, 0:200, ""),
    cex.names = 0.7, xlab = "FAD change (100 = unchanged)",
    ylab = "Frequency [%]", main = "Connectivity change histogram")
  grDevices::dev.off()
}
