## ---------------------------------------------------------------------------
## FAD - Foreground Area Density for R/RStudio
## ---------------------------------------------------------------------------

app_dir <- local({
  option_dir <- getOption("fad.app_dir", "")
  if (is.character(option_dir) && length(option_dir) == 1L &&
      nzchar(option_dir)) {
    return(normalizePath(option_dir, mustWork = FALSE))
  }
  args <- commandArgs(trailingOnly = FALSE)
  file_arg <- sub("^--file=", "", grep("^--file=", args, value = TRUE))
  if (length(file_arg) == 1L && nzchar(file_arg)) {
    return(normalizePath(dirname(file_arg), mustWork = FALSE))
  }
  if (file.exists(file.path(getwd(), "app.R"))) {
    return(normalizePath(getwd(), mustWork = FALSE))
  }
  normalizePath(getwd(), mustWork = FALSE)
})

source(file.path(app_dir, "R", "fad.R"), local = FALSE)
source(file.path(app_dir, "R", "fad_change.R"), local = FALSE)
plugin_version <- readLines(file.path(app_dir, "VERSION"), warn = FALSE)[1]

required_packages <- c("shiny", "terra")
missing_packages <- required_packages[!vapply(required_packages,
                                              requireNamespace,
                                              logical(1), quietly = TRUE)]
if (length(missing_packages) > 0L) {
  message("FAD: installing required R packages: ",
          paste(missing_packages, collapse = ", "))
  repos <- getOption("repos")
  if (is.null(repos) || length(repos) == 0L ||
      identical(unname(repos["CRAN"]), "@CRAN@")) {
    repos <- c(CRAN = "https://cloud.r-project.org")
  }
  utils::install.packages(missing_packages, repos = repos)
}

library(shiny)

palette <- fad_read_palette(file.path(app_dir, "R", "frag_colormap.txt"))
palette_colors <- grDevices::rgb(
  palette$red[1:101], palette$green[1:101], palette$blue[1:101],
  maxColorValue = 255)
change_palette <- fad_read_palette(
  file.path(app_dir, "R", "frag_change_colormap.txt"))
change_palette_colors <- grDevices::rgb(
  change_palette$red[1:201], change_palette$green[1:201],
  change_palette$blue[1:201], maxColorValue = 255)

ui <- fluidPage(
  titlePanel(sprintf("FAD - Foreground Area Density %s", plugin_version)),
  tabsetPanel(
    tabPanel("Status",
      sidebarLayout(
        sidebarPanel(
          fileInput("input", "Input TIFF/GeoTIFF",
                    accept = c(".tif", ".tiff", "image/tiff")),
          numericInput("window", "Window size (odd, pixels)", 27,
                       min = 3, step = 2),
          textInput("outdir", "Output folder", getwd()),
          actionButton("run", "Run FAD"),
          tags$p(tags$small(
            paste("Input: single-band 8-bit TIFF with GTB values",
                  "0=missing, 1=background, 2=foreground, 3/4 optional."))),
          width = 4
        ),
        mainPanel(
          verbatimTextOutput("log"),
          tableOutput("stats"),
          plotOutput("hist", height = "420px"),
          width = 8
        )
      )
    ),
    tabPanel("Change",
      sidebarLayout(
        sidebarPanel(
          fileInput("change_a", "FAD status A (T1)",
                    accept = c(".tif", ".tiff", "image/tiff")),
          fileInput("change_b", "FAD status B (T2)",
                    accept = c(".tif", ".tiff", "image/tiff")),
          textInput("change_outdir", "Output folder", getwd()),
          actionButton("change_run", "Run FAD change"),
          tags$p(tags$small(
            paste("Both inputs must be FAD status outputs with the same",
                  "window and grid. Value 100 = unchanged; 250 = forest",
                  "gain, 251 = forest loss."))),
          width = 4
        ),
        mainPanel(
          verbatimTextOutput("change_log"),
          tableOutput("change_stats"),
          plotOutput("change_hist", height = "420px"),
          width = 8
        )
      )
    )
  )
)

server <- function(input, output, session) {
  state <- reactiveValues(log = "Select an input image and click Run FAD.",
                          stats = NULL, paths = NULL)

  fad_error <- function(message) {
    message <- as.character(message)
    state$log <- paste("FAD error:", message)
    state$stats <- NULL
    state$paths <- NULL
    showModal(modalDialog(
      title = "FAD error",
      message,
      easyClose = TRUE,
      footer = modalButton("Close")))
  }

  pending <- reactiveValues(name = NULL, window = NULL, outdir = NULL,
                            out_tif = NULL, datapath = NULL)

  run_processing <- function(name, window, outdir, out_tif, datapath) {
    tryCatch({
      withProgress(message = "Computing FAD...", value = 0, {
        incProgress(0.1, detail = "Reading input")
        r <- terra::rast(datapath)
        incProgress(0.2, detail = "Moving window")
        result <- fad_compute(r, window)
        incProgress(0.5, detail = "Writing result")
        resolution <- terra::res(result$raster)
        pixel_size <- if (length(resolution) > 0L) abs(resolution[1]) else 1
        fad_write_output(result$raster, out_tif, palette, window, pixel_size,
                         plugin_version)
        out_stem <- tools::file_path_sans_ext(out_tif)
        fad_write_stats(result$stats, out_stem, palette, basename(name), window,
                        plugin_version)
        incProgress(0.4, detail = "Done")
      })

      state$stats <- result$stats
      state$paths <- c(
        tif = out_tif,
        txt = paste0(tools::file_path_sans_ext(out_tif), ".txt"),
        csv = paste0(tools::file_path_sans_ext(out_tif), ".csv"),
        png = paste0(tools::file_path_sans_ext(out_tif), ".png")
      )
      state$log <- paste(
        "FAD finished",
        paste("Window:", window, "x", window),
        paste("Result:", out_tif),
        paste("Statistics:", state$paths[["txt"]], state$paths[["csv"]],
              state$paths[["png"]]),
        sep = "\n")
    }, error = function(e) {
      fad_error(conditionMessage(e))
    })
  }

  observeEvent(input$run, {
    req(input$input)
    window <- as.integer(input$window)
    if (is.na(window) || window < 3L || window %% 2L == 0L) {
      fad_error("The window size must be an odd number >= 3.")
      return()
    }
    outdir <- trimws(input$outdir)
    if (!dir.exists(outdir)) {
      fad_error(paste("Output folder does not exist:", outdir))
      return()
    }

    name <- input$input$name
    stem <- tools::file_path_sans_ext(basename(name))
    out_tif <- file.path(outdir, sprintf("%s_frag_fad_%d.tif", stem, window))

    if (file.exists(out_tif)) {
      pending$name <- name
      pending$window <- window
      pending$outdir <- outdir
      pending$out_tif <- out_tif
      pending$datapath <- input$input$datapath
      showModal(modalDialog(
        title = "Overwrite existing result?",
        paste0("The result already exists:\n", out_tif,
               "\n\nOverwrite the raster and its statistics files?"),
        easyClose = TRUE,
        footer = tagList(
          modalButton("Cancel"),
          actionButton("overwrite_yes", "Overwrite", class = "btn-danger"))))
      return()
    }

    run_processing(name, window, outdir, out_tif, input$input$datapath)
  })

  observeEvent(input$overwrite_yes, {
    removeModal()
    req(pending$out_tif)
    run_processing(pending$name, pending$window, pending$outdir,
                   pending$out_tif, pending$datapath)
  })

  output$log <- renderText(state$log)

  output$stats <- renderTable({
    req(state$stats)
    s <- state$stats
    data.frame(
      Class = c("Rare", "Patchy", "Transitional", "Dominant", "Interior",
                "FAD_av", "AVcon"),
      Value = c(s$rare, s$patchy, s$transitional, s$dominant, s$interior,
                sprintf("%.6f", s$fad_av), sprintf("%.6f", s$avcon)),
      Percent = c(sprintf("%.3f", s$percent$rare),
                  sprintf("%.3f", s$percent$patchy),
                  sprintf("%.3f", s$percent$transitional),
                  sprintf("%.3f", s$percent$dominant),
                  sprintf("%.3f", s$percent$interior), "", "")
    )
  }, striped = TRUE, bordered = TRUE)

  output$hist <- renderPlot({
    req(state$stats)
    s <- state$stats
    proportions <- if (s$foreground > 0) s$frequency[1:101] / s$foreground * 100 else rep(0, 101)
    graphics::barplot(
      proportions, col = palette_colors, border = NA,
      xlab = "FAD", ylab = "Frequency [%]",
      main = "Foreground pixel histogram",
      names.arg = ifelse((0:100) %% 20 == 0, 0:100, ""),
      cex.names = 0.8)
  })
}


  change_state <- reactiveValues(log = "Select two FAD status rasters.",
                                 stats = NULL, paths = NULL)
  change_pending <- reactiveValues(a = NULL, b = NULL, outdir = NULL,
                                   datapath_a = NULL, datapath_b = NULL)

  change_error <- function(message) {
    message <- as.character(message)
    change_state$log <- paste("FAD change error:", message)
    change_state$stats <- NULL
    showModal(modalDialog(title = "FAD change error", message,
                          easyClose = TRUE, footer = modalButton("Close")))
  }

  run_change <- function(name_a, name_b, outdir, datapath_a, datapath_b) {
    tryCatch({
      withProgress(message = "Computing FAD change...", value = 0, {
        incProgress(0.2, detail = "Reading status rasters")
        a <- terra::rast(datapath_a)
        b <- terra::rast(datapath_b)
        tags <- fad_change_check(a, b)
        incProgress(0.3, detail = "Comparing")
        result <- fad_change_compute(a, b)
        out_tif <- file.path(outdir, "FOS_change.tif")
        incProgress(0.3, detail = "Writing result")
        fad_change_write(result$raster, result$stats, out_tif, tags$a$raw,
                         change_palette, plugin_version)
        stem <- tools::file_path_sans_ext(out_tif)
        fad_change_write_stats(result$stats, stem, change_palette, name_a,
                               name_b, out_tif)
        incProgress(0.2, detail = "Done")
      })
      change_state$stats <- result$stats
      change_state$paths <- c(tif = out_tif, txt = paste0(stem, ".txt"),
                              csv = paste0(stem, ".csv"),
                              png = paste0(stem, ".png"))
      change_state$log <- paste(
        "FAD change finished",
        paste("Result:", out_tif),
        paste("Statistics:", change_state$paths[["txt"]],
              change_state$paths[["csv"]], change_state$paths[["png"]]),
        sep = "\n")
    }, error = function(e) change_error(conditionMessage(e)))
  }

  observeEvent(input$change_run, {
    req(input$change_a, input$change_b)
    outdir <- trimws(input$change_outdir)
    if (!dir.exists(outdir)) {
      change_error(paste("Output folder does not exist:", outdir))
      return()
    }
    out_tif <- file.path(outdir, "FOS_change.tif")
    if (file.exists(out_tif)) {
      change_pending$a <- input$change_a$name
      change_pending$b <- input$change_b$name
      change_pending$outdir <- outdir
      change_pending$datapath_a <- input$change_a$datapath
      change_pending$datapath_b <- input$change_b$datapath
      showModal(modalDialog(
        title = "Overwrite existing change result?",
        paste0("The result already exists:\n", out_tif,
               "\n\nOverwrite the raster and its statistics files?"),
        easyClose = TRUE,
        footer = tagList(modalButton("Cancel"),
                         actionButton("change_overwrite_yes", "Overwrite",
                                      class = "btn-danger"))))
      return()
    }
    run_change(input$change_a$name, input$change_b$name, outdir,
               input$change_a$datapath, input$change_b$datapath)
  })

  observeEvent(input$change_overwrite_yes, {
    removeModal()
    req(change_pending$datapath_a)
    run_change(change_pending$a, change_pending$b, change_pending$outdir,
               change_pending$datapath_a, change_pending$datapath_b)
  })

  output$change_log <- renderText(change_state$log)
  output$change_stats <- renderTable({
    req(change_state$stats)
    s <- change_state$stats
    data.frame(
      Item = c("FAD_av A", "FAD_av B", "AVcon A", "AVcon B",
               "High decrease", "Medium decrease", "Low decrease",
               "Insignificant", "Low increase", "Medium increase",
               "High increase", "Forest gain", "Forest loss"),
      Value = c(sprintf("%.6f", s$fad_a), sprintf("%.6f", s$fad_b),
                sprintf("%.6f", s$avcon_a), sprintf("%.6f", s$avcon_b),
                s$change$high_decrease, s$change$medium_decrease,
                s$change$low_decrease, s$change$insignificant,
                s$change$low_increase, s$change$medium_increase,
                s$change$high_increase, s$change$fg_gain, s$change$fg_loss))
  }, striped = TRUE, bordered = TRUE)

  output$change_hist <- renderPlot({
    req(change_state$stats)
    s <- change_state$stats
    proportions <- if (s$fg_ab > 0) s$frequency[1:201] / s$fg_ab * 100 else rep(0, 201)
    graphics::barplot(
      proportions, col = change_palette_colors, border = NA,
      xlab = "FAD change (100 = unchanged)", ylab = "Frequency [%]",
      main = "Connectivity change histogram",
      names.arg = ifelse((0:200) %% 25 == 0, 0:200, ""), cex.names = 0.7)
  })

shinyApp(ui, server)
