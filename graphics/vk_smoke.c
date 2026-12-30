/* SPDX-License-Identifier: MIT
 * Prepared offscreen GPU clear/copy/readback test. No window or display changes.
 * Requires the reviewed AArch64 Linux Vulkan loader + Turnip KGSL runtime in RAM.
 * Object-only build in this phase; do not mistake it for a linked test program.
 */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <vulkan/vulkan.h>

#define CHECK(expr) do { result=(expr);if (result!=VK_SUCCESS) { failed=#expr;goto done; } } while (0)

int main(void) {
    alarm(8); /* Worker limit; never replace the independent PID1 timer. */
    VkResult result=VK_SUCCESS;
    const char *failed="no-Adreno650";
    VkInstance instance=VK_NULL_HANDLE;VkDevice device=VK_NULL_HANDLE;
    VkImage image=VK_NULL_HANDLE;VkBuffer buffer=VK_NULL_HANDLE;
    VkDeviceMemory image_memory=VK_NULL_HANDLE,buffer_memory=VK_NULL_HANDLE;
    VkCommandPool pool=VK_NULL_HANDLE;VkFence fence=VK_NULL_HANDLE;
    VkPhysicalDevice physical=VK_NULL_HANDLE;
    VkPhysicalDeviceProperties props={0};
    int passed=0,submitted=0,completed=0;
    VkApplicationInfo app={.sType=VK_STRUCTURE_TYPE_APPLICATION_INFO,.pApplicationName="Apollo RAM GPU probe",.apiVersion=VK_API_VERSION_1_0};
    VkInstanceCreateInfo create={.sType=VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO,.pApplicationInfo=&app};
    CHECK(vkCreateInstance(&create,NULL,&instance));
    uint32_t count=0;CHECK(vkEnumeratePhysicalDevices(instance,&count,NULL));
    if (!count || count>8) goto done;
    VkPhysicalDevice devices[8];CHECK(vkEnumeratePhysicalDevices(instance,&count,devices));
    for (uint32_t i=0;i<count;++i) {
        vkGetPhysicalDeviceProperties(devices[i],&props);
        if (props.vendorID==0x5143 && props.deviceType!=VK_PHYSICAL_DEVICE_TYPE_CPU && strstr(props.deviceName,"650")) {
            physical=devices[i];break;
        }
    }
    if (!physical) goto done;
    uint32_t families=0;vkGetPhysicalDeviceQueueFamilyProperties(physical,&families,NULL);
    if (!families || families>32) { failed="queue-family-limit";goto done; }
    VkQueueFamilyProperties family[32];vkGetPhysicalDeviceQueueFamilyProperties(physical,&families,family);
    uint32_t queue_index=UINT32_MAX;
    for (uint32_t i=0;i<families;++i) if (family[i].queueCount && (family[i].queueFlags&VK_QUEUE_GRAPHICS_BIT)) { queue_index=i;break; }
    if (queue_index==UINT32_MAX) { failed="no-graphics-queue";goto done; }
    float priority=1;
    VkDeviceQueueCreateInfo queue_create={.sType=VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO,.queueFamilyIndex=queue_index,.queueCount=1,.pQueuePriorities=&priority};
    VkDeviceCreateInfo device_create={.sType=VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO,.queueCreateInfoCount=1,.pQueueCreateInfos=&queue_create};
    CHECK(vkCreateDevice(physical,&device_create,NULL,&device));
    VkQueue queue;vkGetDeviceQueue(device,queue_index,0,&queue);
    VkImageCreateInfo image_create={.sType=VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO,.imageType=VK_IMAGE_TYPE_2D,.format=VK_FORMAT_R8G8B8A8_UNORM,
        .extent={8,8,1},.mipLevels=1,.arrayLayers=1,.samples=VK_SAMPLE_COUNT_1_BIT,.tiling=VK_IMAGE_TILING_OPTIMAL,
        .usage=VK_IMAGE_USAGE_TRANSFER_DST_BIT|VK_IMAGE_USAGE_TRANSFER_SRC_BIT,.sharingMode=VK_SHARING_MODE_EXCLUSIVE,.initialLayout=VK_IMAGE_LAYOUT_UNDEFINED};
    CHECK(vkCreateImage(device,&image_create,NULL,&image));
    VkBufferCreateInfo buffer_create={.sType=VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO,.size=256,.usage=VK_BUFFER_USAGE_TRANSFER_DST_BIT,.sharingMode=VK_SHARING_MODE_EXCLUSIVE};
    CHECK(vkCreateBuffer(device,&buffer_create,NULL,&buffer));
    VkPhysicalDeviceMemoryProperties memory;vkGetPhysicalDeviceMemoryProperties(physical,&memory);
    VkMemoryRequirements image_req,buffer_req;vkGetImageMemoryRequirements(device,image,&image_req);vkGetBufferMemoryRequirements(device,buffer,&buffer_req);
    if (image_req.size>16*1024*1024 || buffer_req.size>16*1024*1024) { failed="allocation-limit";goto done; }
    uint32_t image_type=UINT32_MAX,buffer_type=UINT32_MAX;
    for (uint32_t i=0;i<memory.memoryTypeCount;++i) {
        if ((image_req.memoryTypeBits&(1u<<i)) && image_type==UINT32_MAX) image_type=i;
        VkMemoryPropertyFlags need=VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT|VK_MEMORY_PROPERTY_HOST_COHERENT_BIT;
        if ((buffer_req.memoryTypeBits&(1u<<i)) && (memory.memoryTypes[i].propertyFlags&need)==need) buffer_type=i;
    }
    if (image_type==UINT32_MAX || buffer_type==UINT32_MAX) { failed="memory-types";goto done; }
    VkMemoryAllocateInfo alloc={.sType=VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO,.allocationSize=image_req.size,.memoryTypeIndex=image_type};
    CHECK(vkAllocateMemory(device,&alloc,NULL,&image_memory));CHECK(vkBindImageMemory(device,image,image_memory,0));
    alloc.allocationSize=buffer_req.size;alloc.memoryTypeIndex=buffer_type;
    CHECK(vkAllocateMemory(device,&alloc,NULL,&buffer_memory));CHECK(vkBindBufferMemory(device,buffer,buffer_memory,0));
    VkCommandPoolCreateInfo pool_create={.sType=VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO,.queueFamilyIndex=queue_index};
    CHECK(vkCreateCommandPool(device,&pool_create,NULL,&pool));
    VkCommandBufferAllocateInfo commands={.sType=VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO,.commandPool=pool,.level=VK_COMMAND_BUFFER_LEVEL_PRIMARY,.commandBufferCount=1};
    VkCommandBuffer command;CHECK(vkAllocateCommandBuffers(device,&commands,&command));
    VkCommandBufferBeginInfo begin={.sType=VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO,.flags=VK_COMMAND_BUFFER_USAGE_ONE_TIME_SUBMIT_BIT};
    CHECK(vkBeginCommandBuffer(command,&begin));
    VkImageSubresourceRange range={.aspectMask=VK_IMAGE_ASPECT_COLOR_BIT,.levelCount=1,.layerCount=1};
    VkImageMemoryBarrier barrier={.sType=VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER,.dstAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT,
        .oldLayout=VK_IMAGE_LAYOUT_UNDEFINED,.newLayout=VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,.srcQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED,
        .dstQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED,.image=image,.subresourceRange=range};
    vkCmdPipelineBarrier(command,VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT,VK_PIPELINE_STAGE_TRANSFER_BIT,0,0,NULL,0,NULL,1,&barrier);
    VkClearColorValue red={.float32={1,0,0,1}};
    vkCmdClearColorImage(command,image,VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL,&red,1,&range);
    barrier.srcAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT;barrier.dstAccessMask=VK_ACCESS_TRANSFER_READ_BIT;
    barrier.oldLayout=VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL;barrier.newLayout=VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL;
    vkCmdPipelineBarrier(command,VK_PIPELINE_STAGE_TRANSFER_BIT,VK_PIPELINE_STAGE_TRANSFER_BIT,0,0,NULL,0,NULL,1,&barrier);
    VkBufferImageCopy copy={.imageSubresource={.aspectMask=VK_IMAGE_ASPECT_COLOR_BIT,.layerCount=1},.imageExtent={8,8,1}};
    vkCmdCopyImageToBuffer(command,image,VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL,buffer,1,&copy);
    VkBufferMemoryBarrier host={.sType=VK_STRUCTURE_TYPE_BUFFER_MEMORY_BARRIER,.srcAccessMask=VK_ACCESS_TRANSFER_WRITE_BIT,
        .dstAccessMask=VK_ACCESS_HOST_READ_BIT,.srcQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED,.dstQueueFamilyIndex=VK_QUEUE_FAMILY_IGNORED,.buffer=buffer,.size=VK_WHOLE_SIZE};
    vkCmdPipelineBarrier(command,VK_PIPELINE_STAGE_TRANSFER_BIT,VK_PIPELINE_STAGE_HOST_BIT,0,0,NULL,1,&host,0,NULL);
    CHECK(vkEndCommandBuffer(command));
    VkFenceCreateInfo fence_create={.sType=VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};CHECK(vkCreateFence(device,&fence_create,NULL,&fence));
    VkSubmitInfo submit={.sType=VK_STRUCTURE_TYPE_SUBMIT_INFO,.commandBufferCount=1,.pCommandBuffers=&command};
    CHECK(vkQueueSubmit(queue,1,&submit,fence));submitted=1;
    CHECK(vkWaitForFences(device,1,&fence,VK_TRUE,1000000000));completed=1;
    void *mapped=NULL;CHECK(vkMapMemory(device,buffer_memory,0,VK_WHOLE_SIZE,0,&mapped));
    const unsigned char *pixels=mapped;passed=1;
    for (unsigned i=0;i<64;++i) if (pixels[4*i]!=255 || pixels[4*i+1]!=0 || pixels[4*i+2]!=0 || pixels[4*i+3]!=255) passed=0;
    vkUnmapMemory(device,buffer_memory);failed=passed ? "none":"pixel-mismatch";
done:
    for (char *p=props.deviceName;*p;++p) if (*p=='"' || *p=='\\' || (unsigned char)*p<32) *p='_';
    printf("{\"stage\":\"vulkan-offscreen-clear\",\"passed\":%s,\"gpu\":\"%s\",\"vendor_id\":%u,\"failure\":\"%s\","
           "\"vk_result\":%d,\"pixels_checked\":%u,\"display_changed\":false,\"shader_pipeline_tested\":false}\n",
           passed ? "true":"false",props.deviceName,props.vendorID,failed,result,passed ? 64:0);
    fflush(stdout);
    /* Do not perform potentially unbounded idle/teardown after a fence timeout. */
    if (submitted && !completed) _Exit(1);
    if (device) {
        if (fence) vkDestroyFence(device,fence,NULL);
        if (pool) vkDestroyCommandPool(device,pool,NULL);
        if (buffer) vkDestroyBuffer(device,buffer,NULL);
        if (image) vkDestroyImage(device,image,NULL);
        if (buffer_memory) vkFreeMemory(device,buffer_memory,NULL);
        if (image_memory) vkFreeMemory(device,image_memory,NULL);
        vkDestroyDevice(device,NULL);
    }
    if (instance) vkDestroyInstance(instance,NULL);
    return passed ? 0:1;
}
