cmake_minimum_required(VERSION 3.22.1)
project(holes C)
add_library(holes SHARED holes.c)
target_link_options(holes PRIVATE "-Wl,-z,max-page-size=16384")
